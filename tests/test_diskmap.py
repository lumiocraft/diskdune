import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import diskmap


def make_tree():
    root = tempfile.mkdtemp()
    def w(rel, size, age_days=0):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.truncate(size)
        if age_days:
            old = time.time() - age_days * 86400
            os.utime(path, (old, old))
        return path
    w("app/src/main.py", 1000)
    w("app/src/util.py", 2000)
    w("app/node_modules/heavy/index.js", 50000)
    w("logs/app.log", 30000, age_days=400)
    w("logs/old.log", 80000, age_days=800)
    w("data/dump.sql", 200000, age_days=10)
    os.symlink(os.path.join(root, "data/dump.sql"), os.path.join(root, "data/link.sql"))
    return root


class TestScan(unittest.TestCase):
    def setUp(self):
        self.root = make_tree()

    def test_totals(self):
        node, big, skipped = diskmap.scan(self.root)
        self.assertEqual(node.size, 1000 + 2000 + 50000 + 30000 + 80000 + 200000)
        self.assertEqual(node.files, 6)
        self.assertIn("app", node.children)
        self.assertEqual(node.children["logs"].size, 110000)
        # symlink not counted
        self.assertEqual(len(big), 6)

    def test_exclude(self):
        node, big, skipped = diskmap.scan(self.root, excludes=("node_modules",))
        self.assertNotIn("node_modules", node.children.get("app", diskmap.Node("x")).children)
        self.assertEqual(node.size, 313000)

    def test_json_shape(self):
        node, _, _ = diskmap.scan(self.root)
        d = node.to_dict()
        self.assertEqual(d["size"], node.size)
        names = [c["path"] for c in d["children"]]
        self.assertTrue(any(p.endswith("data") for p in names))

    def test_missing_dir(self):
        with self.assertRaises(SystemExit):
            diskmap.scan("/does/not/exist-anywhere")


class TestFormat(unittest.TestCase):
    def test_human(self):
        self.assertEqual(diskmap.human(512), "512 B")
        self.assertEqual(diskmap.human(2048), "2.0 KiB")
        self.assertEqual(diskmap.human(5 * 1024 ** 2), "5.0 MiB")
        self.assertEqual(diskmap.human(3 * 1024 ** 3), "3.0 GiB")

    def test_parse_size(self):
        self.assertEqual(diskmap.parse_size("500m"), 500 * 1024 ** 2)
        self.assertEqual(diskmap.parse_size("2G"), 2 * 1024 ** 3)
        self.assertEqual(diskmap.parse_size("1024"), 1024)
        self.assertEqual(diskmap.parse_size("1.5k"), 1536)

    def test_bar(self):
        self.assertEqual(diskmap.bar(0.0), "░" * 24)
        self.assertEqual(diskmap.bar(1.0), "█" * 24)
        self.assertEqual(diskmap.bar(0.5).count("█"), 12)

    def test_age(self):
        now = time.time()
        self.assertEqual(diskmap.age_days(now - 400 * 86400, now), 400)
        self.assertEqual(diskmap.age_days(now + 1000, now), 0)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.root = make_tree()

    def test_basic_run(self):
        self.assertEqual(diskmap.main([self.root, "--no-color"]), 0)

    def test_json(self):
        self.assertEqual(diskmap.main([self.root, "--json"]), 0)

    def test_biggest_and_old(self):
        self.assertEqual(diskmap.main([self.root, "--no-color", "--biggest", "3",
                                       "--old", "365", "--depth", "2"]), 0)

    def test_fail_if_over(self):
        self.assertEqual(diskmap.main([self.root, "--no-color", "--fail-if-over", "100k"]), 1)
        self.assertEqual(diskmap.main([self.root, "--no-color", "--fail-if-over", "10m"]), 0)
        self.assertEqual(diskmap.main([self.root, "--fail-if-over", "bogus"]), 2)

    def test_render_old_flags_aged_files(self):
        node, big, _ = diskmap.scan(self.root)
        lines = diskmap.render_old(big, diskmap.Palette(False), 5, 365, time.time())
        text = "\n".join(lines)
        self.assertIn("800d", text)
        self.assertIn("old.log", text)
        self.assertNotIn("main.py", text)


if __name__ == "__main__":
    unittest.main()
