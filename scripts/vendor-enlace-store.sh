#!/bin/sh
# Copy enlace-store's no-bundler browser build (global EnlaceStore) into annals' page assets,
# where the Discuss with AI panel reads and writes the reader's buttons in the platform's per-user store.
# Usage: scripts/vendor-enlace-store.sh [path to the enlace_auth checkout's js/ folder]
#   (build it first there: npm ci && npm run build:iife)
# Beside the script go the licence, SOURCE_COMMIT (the checkout's commit) and SOURCE.json: the commit,
# the version and a sha256 of each file, which tests/test_discuss_store_ui.py checks.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
src=${1:-"$here/../../i/enlace_auth/js"}
dst="$here/annals/data/ui/vendor/enlace-store"
mkdir -p "$dst"
cp "$src/dist/enlace-store.min.js" "$dst/"
cp "$src/LICENSE" "$dst/LICENSE"
git -C "$src" rev-parse HEAD > "$dst/SOURCE_COMMIT"
python3 - "$src" "$dst" <<'PY'
import hashlib, json, pathlib, subprocess, sys
src, dst = map(pathlib.Path, sys.argv[1:])
files = sorted(p.name for p in dst.iterdir() if p.is_file() and p.name != "SOURCE.json" and not p.name.startswith("."))
manifest = {
    "package": "enlace-store",
    "version": json.loads((src / "package.json").read_text())["version"],
    "commit": subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip(),
    "repository": "https://github.com/i2mint/enlace_auth",
    "licence": "MIT",
    "sha256": {name: hashlib.sha256((dst / name).read_bytes()).hexdigest() for name in files},
}
(dst / "SOURCE.json").write_text(json.dumps(manifest, indent=1) + "\n")
print("vendored enlace-store", manifest["version"], manifest["commit"][:7], "-", len(files), "files")
PY
