#!/bin/sh
# Vendor discuss-with-ai's widget (the page side is app.js, discussPanel). Usage: scripts/vendor-discuss-with-ai.sh [built checkout]
here=$(cd "$(dirname "$0")" && pwd); exec "$here/vendor.sh" discuss-with-ai "${1:-$here/../../../tt/discuss-with-ai}" dist/discuss-with-ai.min.js https://github.com/thorwhalen/discuss-with-ai
