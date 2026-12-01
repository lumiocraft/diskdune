"""Build a realistic fake project disk and capture a real diskdune run."""
import os, random, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
random.seed(11)

def main():
    root = tempfile.mkdtemp(prefix="diskdune-demo-")
    def w(rel, size, age=0):
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.truncate(size)
        if age:
            old = time.time() - age * 86400
            os.utime(path, (old, old))
    # a believable dev machine corner
    w("projects/shop/node_modules/.cache/webpack.pack", 412 * 1024**2, 210)
    w("projects/shop/node_modules/react/index.js", 90 * 1024**2, 205)
    w("projects/shop/node_modules/lodash/lodash.js", 70 * 1024**2, 205)
    w("projects/shop/dist/bundle.js", 24 * 1024**2, 12)
    w("projects/shop/src/index.ts", 40 * 1024, 3)
    w("projects/api/venv/lib/python3.11/site-packages/torch/lib/libtorch.so", 780 * 1024**2, 320)
    w("projects/api/venv/lib/python3.11/site-packages/numpy/core/multiarray.so", 88 * 1024**2, 320)
    w("projects/api/app/main.py", 30 * 1024, 1)
    w("downloads/ubuntu-26.04.iso", 5 * 1024**3, 400)
    w("downloads/conference-talk.mp4", 1 * 1024**3, 550)
    w("backups/home-2025-12.tar.zst", 900 * 1024**2, 340)
    w("backups/home-2026-10.tar.zst", 950 * 1024**2, 40)
    w("logs/app-2026-09.log", 300 * 1024**2, 500)
    w("logs/app-current.log", 12 * 1024**2, 0)
    env = dict(os.environ, DISKDUNE_FORCE_COLOR="1")
    out = subprocess.run([sys.executable, os.path.join(ROOT, "diskdune.py"), root,
                          "--depth", "2", "--top", "6", "--biggest", "5", "--old", "300"],
                         env=env, capture_output=True, text=True)
    with open(os.path.join(ROOT, "docs", "scan.txt"), "w") as fh:
        fh.write(out.stdout.replace(root, "/home/ada"))
    print("captured, exit", out.returncode)

if __name__ == "__main__":
    main()
