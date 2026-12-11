#!/bin/bash
# Wrap a built DXE driver into a firmware file (.ffs) with its dependency,
# PE32 and name sections, using the cached edk2 BaseTools on the board.
#
# Usage: make_ffs.sh NAME FILE_GUID DRIVER.efi DRIVER.depex OUT.ffs
set -euo pipefail

[ $# -eq 5 ] || { sed -n '2,5p' "$0" >&2; exit 2; }
NAME=$1 GUID=$2 EFI=$3 DEPEX=$4 OUT=$5

TOOLS=/root/bios/smu-patch/.cache/edk2/BaseTools/Source/C/bin
for f in "$EFI" "$DEPEX" "$TOOLS/GenSec" "$TOOLS/GenFfs"; do
  [ -f "$f" ] || { echo "error: missing $f" >&2; exit 1; }
done

WORK=$(mktemp -d)
trap 'find "$WORK" -type f -exec unlink {} \; ; rmdir "$WORK"' EXIT

"$TOOLS/GenSec" -s EFI_SECTION_DXE_DEPEX -o "$WORK/dep.sec" "$DEPEX"
"$TOOLS/GenSec" -s EFI_SECTION_PE32 -o "$WORK/pe.sec" "$EFI"
"$TOOLS/GenSec" -s EFI_SECTION_USER_INTERFACE -n "$NAME" -o "$WORK/ui.sec"
"$TOOLS/GenFfs" -t EFI_FV_FILETYPE_DRIVER -g "$GUID" -o "$OUT" \
  -i "$WORK/dep.sec" -i "$WORK/pe.sec" -i "$WORK/ui.sec"

ls -l "$OUT"
sha256sum "$EFI" "$OUT"
