#!/bin/sh
# Vendor enlace-store's browser build (global EnlaceStore). Usage: scripts/vendor-enlace-store.sh [the checkout's js/ folder]
here=$(cd "$(dirname "$0")" && pwd); exec "$here/vendor.sh" enlace-store "${1:-$here/../../../i/enlace_auth/js}" dist/enlace-store.min.js https://github.com/i2mint/enlace_auth
