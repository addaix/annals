#!/bin/sh
# Copy one npm package's single-file browser build into annals' page assets.
# Usage: scripts/vendor.sh <package> <checkout> <built-file> <repository-url>
#   <checkout>   a built checkout of the package (npm ci && npm run build there)
#   <built-file> the file to copy, relative to the checkout (e.g. dist/discuss-with-ai.min.js)
# Refuses a checkout with uncommitted changes or a HEAD no remote branch holds, so the commit
# written beside the file is one anyone can fetch. Beside it go the LICENSE, SOURCE_COMMIT and
# SOURCE.json (commit, version, licence read from the checkout's package.json, sha256 of each
# file), which the page tests check, so a hand edit or a half copy does not pass.
# Per-package wrappers: vendor-discuss-with-ai.sh, vendor-enlace-store.sh.
set -eu
[ $# -eq 4 ] || { sed -n '2,3p' "$0" >&2; exit 2; }
package=$1 src=$2 file=$3 repo=$4
here=$(cd "$(dirname "$0")/.." && pwd)
dst="$here/annals/data/ui/vendor/$package"
[ -f "$src/$file" ] || { echo "no $src/$file: build the checkout first" >&2; exit 1; }
top=$(git -C "$src" rev-parse --show-toplevel)
[ -z "$(git -C "$top" status --porcelain)" ] || { echo "$top has uncommitted changes: commit them first" >&2; exit 1; }
[ -n "$(git -C "$top" branch -r --contains HEAD)" ] || { echo "$top HEAD is not pushed: push it first" >&2; exit 1; }
mkdir -p "$dst"
cp "$src/$file" "$dst/"
cp "$top/LICENSE" "$dst/LICENSE"
git -C "$top" rev-parse HEAD > "$dst/SOURCE_COMMIT"
python3 - "$package" "$src" "$dst" "$repo" <<'PY'
import hashlib, json, pathlib, subprocess, sys
package, src, dst, repo = sys.argv[1], *map(pathlib.Path, sys.argv[2:4]), sys.argv[4]
meta = json.loads((src / "package.json").read_text())
files = sorted(p.name for p in dst.iterdir() if p.is_file() and p.name != "SOURCE.json" and not p.name.startswith("."))
manifest = {
    "package": package,
    "version": meta["version"],
    "commit": subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip(),
    "repository": repo,
    "licence": meta["license"],
    "sha256": {name: hashlib.sha256((dst / name).read_bytes()).hexdigest() for name in files},
}
(dst / "SOURCE.json").write_text(json.dumps(manifest, indent=1) + "\n")
print("vendored", package, manifest["version"], manifest["commit"][:7], "-", len(files), "files")
PY
