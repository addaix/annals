#!/bin/sh
# Copy discuss-with-ai's built widget into annals' page assets, where a document's page
# loads it on the first press of "Discuss with AI" (the page side is app.js, discussPanel).
# Usage: scripts/vendor-discuss-with-ai.sh [path to a built discuss-with-ai checkout]
#   (build it first: npm ci && npm run build, in that checkout)
# Beside the script go the licence, SOURCE_COMMIT (the checkout's commit) and SOURCE.json:
# the commit, the version and a sha256 of each file, which tests/test_discuss_ui.py checks,
# so a hand edit or a half copy does not pass.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
src=${1:-"$here/../../tt/discuss-with-ai"}
dst="$here/annals/data/ui/vendor/discuss-with-ai"
mkdir -p "$dst"
cp "$src/dist/discuss-with-ai.min.js" "$dst/"
cp "$src/LICENSE" "$dst/LICENSE"
git -C "$src" rev-parse HEAD > "$dst/SOURCE_COMMIT"
python3 - "$src" "$dst" <<'PY'
import hashlib, json, pathlib, subprocess, sys
src, dst = map(pathlib.Path, sys.argv[1:])
files = sorted(p.name for p in dst.iterdir() if p.is_file() and p.name != "SOURCE.json" and not p.name.startswith("."))
manifest = {
    "package": "discuss-with-ai",
    "version": json.loads((src / "package.json").read_text())["version"],
    "commit": subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip(),
    "repository": "https://github.com/thorwhalen/discuss-with-ai",
    "licence": "MIT",
    "sha256": {name: hashlib.sha256((dst / name).read_bytes()).hexdigest() for name in files},
}
(dst / "SOURCE.json").write_text(json.dumps(manifest, indent=1) + "\n")
print("vendored discuss-with-ai", manifest["version"], manifest["commit"][:7], "-", len(files), "files")
PY
