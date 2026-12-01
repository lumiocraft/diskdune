# lumio-diskdune

**A fast, scriptable disk usage analyzer.**

One Python file, standard library only. Scan any directory and see where the space went:
per-directory bars, the biggest files anywhere in the tree, and old files worth reclaiming.
Export the whole tree as JSON, or gate CI on a size budget.

```sh
curl -LO https://github.com/lumiocraft/lumio-diskdune/releases/latest/download/lumio-diskdune.pyz && chmod +x lumio-diskdune.pyz
./lumio-diskdune.pyz ~   # needs only Python 3.9+
```

![diskdune scanning a home directory](docs/scan.png)

[![CI](https://github.com/lumiocraft/lumio-diskdune/actions/workflows/ci.yml/badge.svg)](https://github.com/lumiocraft/lumio-diskdune/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/lumiocraft/lumio-diskdune?color=d97706)](https://github.com/lumiocraft/lumio-diskdune/releases)
[![license: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![python: 3.9+](https://img.shields.io/badge/python-3.9%2B-d97706.svg)](https://www.python.org)

## Why diskdune

Inspired by [ncdu](https://dev.yorhel.nl/ncdu) (21k+ stars with its Zig rewrite), the beloved
interactive disk browser. diskdune answers the questions ncdu's TUI can't in a pipeline -
*which files can I delete, and can my CI fail when a folder grows too big?*

| | ncdu | lumio-diskdune |
|---|---|---|
| Interface | interactive TUI | non-interactive report, made for scripts |
| JSON export of the tree | via export mode | first-class `--json` |
| Old-file reclaim list | no | `--old DAYS` |
| Biggest files anywhere | no | `--biggest N` |
| CI size gate | no | `--fail-if-over 2g`, exit codes |
| Dependencies | C/Zig binary | one Python file, stdlib only |

## Install

```sh
curl -LO https://github.com/lumiocraft/lumio-diskdune/releases/latest/download/lumio-diskdune.pyz
chmod +x lumio-diskdune.pyz
```

Verify the download against the checksums published with the release:

```sh
curl -LO https://github.com/lumiocraft/lumio-diskdune/releases/latest/download/SHA256SUMS.txt
sha256sum -c SHA256SUMS.txt --ignore-missing
```

Or copy `diskdune.py`. It is the whole program.

## Usage

```sh
diskdune ~                          # where did the space go?
diskdune /var --depth 2 --top 15    # deeper, wider tree
diskdune ~ --biggest 10             # 10 biggest files anywhere under ~
diskdune ~ --old 365                # untouched for a year: reclaim candidates
diskdune ~/repo --exclude node_modules --exclude .git
diskdune / --one-file-system        # stay on one mount
diskdune . --json | jq '.children[].size'   # full tree as JSON
diskdune ./dist --fail-if-over 500m         # CI budget gate (exit 1 over 500 MiB)
```

Exit codes: `0` fine, `1` over a `--fail-if-over` budget, `2` bad usage, a missing or
unreadable scan root, or an invalid budget value (`--fail-if-over` is validated before the
scan starts).

How it counts, and its limits:

- Sizes are apparent sizes (`st_size`), not allocated blocks: sparse files report small.
- Hardlinked files count once per path, since each path is what a delete would free.
- Symlinks are never followed and count toward the reported skipped total, alongside
  excluded names and unreadable directories; the root itself must be readable or the run
  fails with exit 2 rather than reporting a false empty scan.
- `--json` exports the tree capped at depth 8 (sizes are still complete at every level).

## Development

```sh
python3 -m unittest discover -s tests   # 19 tests, fixture trees only
python3 scripts/make_demo.py            # regenerate docs/ captures
```

The screenshot and GIF in `docs/` are renders of a real `diskdune` run against the synthetic
disk tree built by `scripts/make_demo.py`.

Contributions are welcome: open an issue first for anything bigger than a bug fix, keep the
tool dependency-free, and add a test with each change.

## License

MIT - see [LICENSE](LICENSE).
