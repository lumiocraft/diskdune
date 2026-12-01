#!/usr/bin/env python3
"""lumio-diskdune: a fast, scriptable disk usage analyzer.

Scans a directory tree, shows where the space went (per-directory bars,
biggest files, old-file reclaim candidates) and exports the full tree as
JSON for dashboards and CI gates. Standard library only, Python 3.9+.
"""
import argparse
import fnmatch
import json
import math
import os
import sys
import time

VERSION = "1.1.0"


class Node:
    __slots__ = ("path", "size", "files", "dirs", "children", "mtime_max", "dev")

    def __init__(self, path):
        self.path = path
        self.size = 0
        self.files = 0
        self.dirs = 0
        self.children = {}
        self.mtime_max = 0.0
        self.dev = None

    def to_dict(self, depth=8):
        out = {"path": self.path, "size": self.size, "files": self.files,
               "dirs": self.dirs}
        if depth > 0 and self.children:
            out["children"] = [c.to_dict(depth - 1)
                               for c in sorted(self.children.values(),
                                               key=lambda c: -c.size)]
        return out


def scan(root, excludes=(), one_file_system=False, progress=None):
    """Iterative scandir walk. Returns (root_node, big_files, skipped_count).

    big_files: list of (size, path, mtime) for every regular file.
    """
    root = os.path.abspath(root)
    root_node = Node(root)
    big_files = []
    skipped = 0
    root_dev = os.stat(root).st_dev

    list(os.scandir(root))  # the root itself must be listable; OSError propagates
    stack = [(root, root_node)]
    while stack:
        path, node = stack.pop()
        try:
            entries = list(os.scandir(path))
        except OSError:
            skipped += 1
            continue
        for entry in entries:
            name = entry.name
            if any(fnmatch.fnmatch(name, pat) for pat in excludes):
                skipped += 1
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                skipped += 1
                continue
            full = os.path.join(path, name)
            if entry.is_symlink():
                skipped += 1
                continue
            if entry.is_dir(follow_symlinks=False):
                if one_file_system and st.st_dev != root_dev:
                    skipped += 1
                    continue
                child = Node(full)
                node.children[name] = child
                stack.append((full, child))
            elif entry.is_file(follow_symlinks=False):
                node.size += st.st_size
                node.files += 1
                node.mtime_max = max(node.mtime_max, st.st_mtime)
                big_files.append((st.st_size, full, st.st_mtime))
        if progress:
            progress(path)

    # roll sizes up the tree
    def rollup(node):
        for child in node.children.values():
            rollup(child)
            node.size += child.size
            node.files += child.files
            node.dirs += 1 + child.dirs
            node.mtime_max = max(node.mtime_max, child.mtime_max)
    rollup(root_node)
    return root_node, big_files, skipped


# ------------------------------------------------------------------ format

def human(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if n < 1024 or unit == "PiB":
            if unit == "B":
                return "%d B" % n
            return "%.1f %s" % (n, unit)
        n /= 1024.0


def age_days(mtime, now):
    return max(0, int((now - mtime) // 86400))


class Palette:
    def __init__(self, enabled):
        self.enabled = enabled

    def _w(self, code, t):
        return "\x1b[%sm%s\x1b[0m" % (code, t) if self.enabled else t

    def red(self, t): return self._w("31", t)
    def yellow(self, t): return self._w("33", t)
    def green(self, t): return self._w("32", t)
    def accent(self, t): return self._w("1;33", t)
    def dim(self, t): return self._w("90", t)
    def bold(self, t): return self._w("1", t)


def bar(frac, width=24):
    filled = int(round(width * max(0.0, min(1.0, frac))))
    return "█" * filled + "░" * (width - filled)


def render_tree(node, pal, top, depth):
    lines = []

    def walk(n, prefix, level):
        if level > depth:
            return
        children = sorted(n.children.values(), key=lambda c: -c.size)[:top]
        for i, child in enumerate(children):
            if n.size == 0:
                frac = 0.0
            else:
                frac = child.size / n.size
            share = 100.0 * frac
            name = os.path.basename(child.path) or child.path
            lines.append("%s%s %5.1f%% %-9s %s" % (
                "  " * level,
                pal.accent(bar(frac, 16)), share, human(child.size),
                pal.bold(name) if level == 0 else name))
            if child.children and level < depth:
                walk(child, prefix + "  ", level + 1)

    lines.append("%s %s  (%d files, %d dirs)" % (
        pal.bold(human(node.size)), pal.dim(node.path), node.files, node.dirs))
    walk(node, "", 0)
    return lines


def render_biggest(big_files, pal, n):
    lines = [pal.bold("Biggest files")]
    for size, path, mtime in sorted(big_files, reverse=True)[:n]:
        lines.append("  %-9s %s" % (pal.yellow(human(size)), pal.dim(path)))
    return lines


def render_old(big_files, pal, n, min_days, now):
    old = [(s, p, m) for s, p, m in big_files if age_days(m, now) >= min_days]
    old.sort(reverse=True)
    total = sum(s for s, _, _ in old)
    lines = [pal.bold("Reclaim candidates") +
             pal.dim(" (not touched in %d+ days, %s total)" % (min_days, human(total)))]
    for size, path, mtime in old[:n]:
        lines.append("  %-9s %4dd  %s" % (pal.red(human(size)),
                                          age_days(mtime, now), pal.dim(path)))
    if not old:
        lines.append(pal.green("  nothing old enough to flag"))
    return lines


# ------------------------------------------------------------------ cli

def parse_size(text):
    units = {"k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4}
    text = text.strip().lower()
    if not text:
        raise ValueError("empty size")
    if text[-1:] in units:
        value = float(text[:-1]) * units[text[-1]]
    else:
        value = float(text)
    if not math.isfinite(value) or value < 0:
        raise ValueError("size must be a finite number >= 0")
    return int(value)


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="diskdune",
        description="Fast, scriptable disk usage analyzer: tree bars, biggest "
                    "files, old-file reclaim candidates, JSON export, CI gates.")
    p.add_argument("--version", action="version", version="diskdune " + VERSION)
    p.add_argument("path", nargs="?", default=".", help="directory to scan")
    p.add_argument("--top", type=int, default=10, help="rows per directory level")
    p.add_argument("--depth", type=int, default=1, help="tree levels to expand")
    p.add_argument("--biggest", type=int, metavar="N", default=0,
                   help="also list the N biggest files")
    p.add_argument("--old", type=int, metavar="DAYS", default=0,
                   help="also list files untouched for DAYS+ days")
    p.add_argument("--exclude", action="append", default=[],
                   help="basename pattern to skip (repeatable)")
    p.add_argument("--one-file-system", action="store_true",
                   help="do not cross mount points")
    p.add_argument("--json", action="store_true", help="dump the tree as JSON")
    p.add_argument("--fail-if-over", metavar="SIZE",
                   help="exit 1 if total size exceeds SIZE (e.g. 500m, 2g)")
    p.add_argument("--no-color", dest="color", action="store_false")
    args = p.parse_args(argv)

    if not os.path.isdir(args.path):
        print("diskdune: %s is not a directory" % args.path, file=sys.stderr)
        return 2
    limit = None
    if args.fail_if_over is not None:
        try:
            limit = parse_size(args.fail_if_over)
        except (ValueError, IndexError, OverflowError):
            print("diskdune: cannot parse --fail-if-over %r (want e.g. 500m, 2g)"
                  % args.fail_if_over, file=sys.stderr)
            return 2

    try:
        node, big_files, skipped = scan(args.path, tuple(args.exclude),
                                        args.one_file_system)
    except OSError as exc:
        print("diskdune: cannot scan %s: %s" % (args.path, exc), file=sys.stderr)
        return 2
    now = time.time()

    if args.json:
        out = node.to_dict()
        out["skipped"] = skipped
        print(json.dumps(out, indent=2))
    else:
        tty = sys.stdout.isatty() if hasattr(sys.stdout, "isatty") else False
        pal = Palette(args.color and (tty or os.environ.get("DISKDUNE_FORCE_COLOR") == "1"))
        lines = [pal.bold("lumio-diskdune"), ""]
        lines += render_tree(node, pal, args.top, args.depth)
        if args.biggest:
            lines.append("")
            lines += render_biggest(big_files, pal, args.biggest)
        if args.old:
            lines.append("")
            lines += render_old(big_files, pal, args.biggest or 10, args.old, now)
        if skipped:
            lines.append("")
            lines.append(pal.dim("skipped %d entr%s (permissions, excludes, links)"
                                 % (skipped, "y" if skipped == 1 else "ies")))
        print("\n".join(lines))

    if limit is not None:
        if node.size > limit:
            if not args.json:
                print("diskdune: %s over limit %s" %
                      (human(node.size), human(limit)), file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
