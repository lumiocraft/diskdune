import os
import re
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import diskdune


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
        node, big, skipped = diskdune.scan(self.root)
        self.assertEqual(node.size, 1000 + 2000 + 50000 + 30000 + 80000 + 200000)
        self.assertEqual(node.files, 6)
        self.assertIn("app", node.children)
        self.assertEqual(node.children["logs"].size, 110000)
        # symlink not counted
        self.assertEqual(len(big), 6)

    def test_exclude(self):
        node, big, skipped = diskdune.scan(self.root, excludes=("node_modules",))
        self.assertNotIn("node_modules", node.children.get("app", diskdune.Node("x")).children)
        self.assertEqual(node.size, 313000)

    def test_json_shape(self):
        node, _, _ = diskdune.scan(self.root)
        d = node.to_dict()
        self.assertEqual(d["size"], node.size)
        names = [c["path"] for c in d["children"]]
        self.assertTrue(any(p.endswith("data") for p in names))

    def test_missing_dir(self):
        with self.assertRaises(OSError):
            diskdune.scan("/does/not/exist-anywhere")


class TestFormat(unittest.TestCase):
    def test_human(self):
        self.assertEqual(diskdune.human(512), "512 B")
        self.assertEqual(diskdune.human(2048), "2.0 KiB")
        self.assertEqual(diskdune.human(5 * 1024 ** 2), "5.0 MiB")
        self.assertEqual(diskdune.human(3 * 1024 ** 3), "3.0 GiB")

    def test_parse_size(self):
        self.assertEqual(diskdune.parse_size("500m"), 500 * 1024 ** 2)
        self.assertEqual(diskdune.parse_size("2G"), 2 * 1024 ** 3)
        self.assertEqual(diskdune.parse_size("1024"), 1024)
        self.assertEqual(diskdune.parse_size("1.5k"), 1536)

    def test_bar(self):
        self.assertEqual(diskdune.bar(0.0), "░" * 24)
        self.assertEqual(diskdune.bar(1.0), "█" * 24)
        self.assertEqual(diskdune.bar(0.5).count("█"), 12)

    def test_age(self):
        now = time.time()
        self.assertEqual(diskdune.age_days(now - 400 * 86400, now), 400)
        self.assertEqual(diskdune.age_days(now + 1000, now), 0)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.root = make_tree()

    def test_basic_run(self):
        self.assertEqual(diskdune.main([self.root, "--no-color"]), 0)

    def test_json(self):
        self.assertEqual(diskdune.main([self.root, "--json"]), 0)

    def test_biggest_and_old(self):
        self.assertEqual(diskdune.main([self.root, "--no-color", "--biggest", "3",
                                       "--old", "365", "--depth", "2"]), 0)

    def test_fail_if_over(self):
        self.assertEqual(diskdune.main([self.root, "--no-color", "--fail-if-over", "100k"]), 1)
        self.assertEqual(diskdune.main([self.root, "--no-color", "--fail-if-over", "10m"]), 0)
        self.assertEqual(diskdune.main([self.root, "--fail-if-over", "bogus"]), 2)

    def test_render_old_flags_aged_files(self):
        node, big, _ = diskdune.scan(self.root)
        lines = diskdune.render_old(big, diskdune.Palette(False), 5, 365, time.time())
        text = "\n".join(lines)
        self.assertIn("800d", text)
        self.assertIn("old.log", text)
        self.assertNotIn("main.py", text)


class AccentColorTest(unittest.TestCase):
    """The highlight color is amber; blue, purple and cyan ANSI codes are never used."""

    def test_accent_is_amber(self):
        self.assertEqual(diskdune.Palette(True).accent("x"), "\x1b[1;33mx\x1b[0m")
        self.assertEqual(diskdune.Palette(False).accent("x"), "x")
        self.assertFalse(hasattr(diskdune.Palette, "cyan"))

    def test_no_blue_family_codes_in_source(self):
        with open(diskdune.__file__, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIsNone(re.search(r'_(?:w|wrap)\("(?:34|35|36|94|95|96)"', src))


if __name__ == "__main__":
    unittest.main()


class TestGateValidationAndRoots(unittest.TestCase):
    """The budget gate and root validation fail loudly, never silently."""

    def run_cli(self, argv):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                rc = diskdune.main(argv)
            except SystemExit as exc:
                rc = exc.code if isinstance(exc.code, int) else 1
        self.assertNotIn("Traceback", err.getvalue())
        return rc, out.getvalue(), err.getvalue()

    def test_missing_root_is_usage_error_exit_2(self):
        rc, _, err = self.run_cli(["/does/not/exist-anywhere"])
        self.assertEqual(rc, 2)
        self.assertIn("not a directory", err)

    def test_unreadable_root_is_exit_2_not_a_zero_size_pass(self):
        import shutil
        import stat
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root can read anything")
        d = tempfile.mkdtemp()
        os.chmod(d, 0)
        try:
            rc, _, _ = self.run_cli([d])
            self.assertEqual(rc, 2)
        finally:
            os.chmod(d, stat.S_IRWXU)
            shutil.rmtree(d, ignore_errors=True)

    def test_empty_gate_value_is_rejected(self):
        rc, _, err = self.run_cli(["--fail-if-over", "", "."])
        self.assertEqual(rc, 2)
        self.assertIn("--fail-if-over", err)

    def test_invalid_negative_and_nonfinite_gates_rejected(self):
        for bad in ("abc", "-5", "nan", "inf", "-inf", "1e500g", "1.5.2"):
            rc, _, _ = self.run_cli(["--fail-if-over", bad, "."])
            self.assertEqual(rc, 2, bad)

    def test_valid_gate_still_works_both_ways(self):
        rc, _, _ = self.run_cli(["--fail-if-over", "900t", "."])
        self.assertEqual(rc, 0)
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "blob"), "wb") as fh:
            fh.write(b"x" * 4096)
        rc, _, _ = self.run_cli(["--fail-if-over", "1k", d])
        self.assertEqual(rc, 1)  # budget overrun is 1, usage errors are 2

    def test_symlinks_count_as_skipped(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "real"), "w") as fh:
            fh.write("data")
        os.symlink("real", os.path.join(d, "lnk"))
        import io
        import json as j
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = diskdune.main(["--json", d])
        self.assertEqual(rc, 0)
        data = j.loads(buf.getvalue())
        self.assertGreaterEqual(data["skipped"], 1)
