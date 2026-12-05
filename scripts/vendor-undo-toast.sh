#!/bin/sh
# Copy undo-toast's script-tag build into annals' page assets, where the undo offer after a
# bulk action (and Move to bin) loads it. It defines window.UndoToast (offerUndo,
# mountUndoToast, advise).
# Usage: scripts/vendor-undo-toast.sh [path to a built undo-toast checkout]
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
src=${1:-"$here/../../tt/undo-toast"}
dst="$here/annals/data/ui/vendor/undo-toast"
mkdir -p "$dst"
cp "$src/dist/undo-toast.global.js" "$src/dist/styles.css" "$dst/"
git -C "$src" rev-parse HEAD > "$dst/SOURCE_COMMIT"
