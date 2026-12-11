#!/bin/bash
# Build a new BIOS image by adding one DXE driver file to the inner DXE volume
# of an existing image, then check the result offline. Nothing is flashed.
#
# Usage: add_driver_image.sh BASE.rom DRIVER.ffs DRIVER.efi OUTDIR TAG
#   BASE.rom    full 16 MB image the new one is built from
#   DRIVER.ffs  the firmware file to add
#   DRIVER.efi  the exact binary that was tested from disk (must be inside the .ffs)
#   OUTDIR      work directory (created); the result is OUTDIR/TAG.rom
set -euo pipefail

[ $# -eq 5 ] || { sed -n '2,10p' "$0" >&2; exit 2; }
BASE=$(readlink -f "$1"); FFS=$(readlink -f "$2"); EFI=$(readlink -f "$3"); OUT=$4; TAG=$5

OUTER_FILE=9E21FD93-9C72-4C15-8C4B-E77F1DB2D792
REPLACE=/root/uefitool-a77/UEFIReplace
EXTRACT=/root/uefitool-a77/uefiextract
FVINSERT=/root/bios/fvinsert.py
CHECK=$(dirname "$(readlink -f "$0")")/check_driver_image.py

for f in "$BASE" "$FFS" "$EFI" "$REPLACE" "$EXTRACT" "$FVINSERT" "$CHECK"; do
  [ -f "$f" ] || { echo "error: missing $f" >&2; exit 1; }
done
[ ! -e "$OUT" ] || { echo "error: $OUT already exists" >&2; exit 1; }

mkdir -p "$OUT"
cd "$OUT"
cp "$BASE" base.rom

"$EXTRACT" base.rom all > extract-base.log 2>&1 || true
INNER=$(find base.rom.dump -type f -path "*$OUTER_FILE*" -path "*Volume image section/body.bin" | head -n 1)
[ -n "$INNER" ] || { echo "error: inner DXE volume not found in the base image" >&2; exit 1; }
cp "$INNER" inner_base.bin

python3 "$FVINSERT" inner_base.bin "$FFS" inner_new.bin
"$REPLACE" base.rom "$OUTER_FILE" 17 inner_new.bin -o "$TAG.rom" > replace.log 2>&1 \
  || { echo "error: UEFIReplace failed" >&2; cat replace.log >&2; exit 1; }

"$EXTRACT" "$TAG.rom" all > "extract-$TAG.log" 2>&1 || true

python3 -I "$CHECK" base.rom "$TAG.rom" inner_new.bin "$EFI" base.rom.report.txt "$TAG.rom.report.txt"
sha256sum base.rom "$TAG.rom"
