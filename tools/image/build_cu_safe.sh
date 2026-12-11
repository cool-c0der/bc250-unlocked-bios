#!/bin/bash
# Build the flash-safe BC250CuUnlock driver from the upstream CU-Unlock source.
#
# Usage: build_cu_safe.sh            (run on the board)
#
# Takes a fresh copy of /root/bios/bigone/BC250-DXEv3-CU-Unlock, converts it
# with make_cu_safe.py, builds it in the edk2 container and leaves
# BC250CuUnlock.efi / .ffs in /root/bios/cutest/.
set -euo pipefail

UPSTREAM=/root/bios/bigone/BC250-DXEv3-CU-Unlock
WORK=/root/bios/bigone/BC250CuUnlock-safe
OUT=/root/bios/cutest
CACHE=/root/bios/smu-patch/.cache
CONVERT=/root/bios/make_cu_safe.py

[ -d "$UPSTREAM" ] || { echo "error: upstream source missing: $UPSTREAM" >&2; exit 1; }
[ -f "$CONVERT" ] || { echo "error: converter missing: $CONVERT" >&2; exit 1; }

if [ -d "$WORK" ]; then
  mv "$WORK" "$WORK.old.$(date +%s)"
fi
mkdir -p "$WORK" "$OUT"
tar -C "$UPSTREAM" --exclude=./.cache --exclude=./Build -cf - . | tar -C "$WORK" -xf -
ln -s "$CACHE" "$WORK/.cache"

python3 "$CONVERT" "$WORK"

cd "$WORK"
if ! CONTAINER_ENGINE=podman-ca ./build_ffs.sh > "$OUT/build-cu-safe.log" 2>&1; then
  echo "error: build failed, see $OUT/build-cu-safe.log" >&2
  tail -n 30 "$OUT/build-cu-safe.log" >&2
  exit 1
fi

cp Build/Output/BC250CuUnlock.efi Build/Output/BC250CuUnlock.ffs "$OUT/"
cp Build/Output/BC250CuUnlock.depex.sec "$OUT/" 2>/dev/null || true
ls -l "$OUT"/BC250CuUnlock.*
sha256sum "$OUT"/BC250CuUnlock.efi "$OUT"/BC250CuUnlock.ffs
