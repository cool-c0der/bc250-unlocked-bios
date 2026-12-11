#!/bin/bash
# flash_region.sh NEW.rom LAST_FLASHED.rom OUT_FINAL.rom LOG
#
# Write only the driver area (0xAE0000-0xDFFFFF) of the BC-250 BIOS chip, the way every earlier
# flash of this board was done:
#   1. read the whole chip,
#   2. stop unless the driver area on the chip equals LAST_FLASHED.rom (nothing unknown is there),
#   3. merge NEW.rom's driver area into that fresh read, so everything else stays as the chip has it,
#   4. write that one area with flashrom (it erases and verifies only blocks that differ),
#   5. read the whole chip back and compare it with the merged image.
# Exit status 0 only when the read-back matches. Run it on the board, from the work directory.
set -u
NEW=$1 LAST=$2 FINAL=$3 LOG=$4
LAYOUT=/root/bios/dxe4.layout
FLASHROM=(flashrom -p internal:laptop=this_is_not_a_laptop -c MX25L12835F/MX25L12873F)

say() { echo "$(date +%T) $*"; }

"${FLASHROM[@]}" -r pre_flash.rom > read_pre.log 2>&1 || { say "ABORT: chip read failed, nothing written"; exit 1; }
python3 - "$NEW" "$LAST" <<'EOF' || { say "ABORT: pre-flash check failed, nothing written"; exit 1; }
import sys
start, end = 0xAE0000, 0xE00000
chip = open("pre_flash.rom", "rb").read()
new = open(sys.argv[1], "rb").read()
last = open(sys.argv[2], "rb").read()
assert len(chip) == len(new) == len(last) == 0x1000000, "image size is not 16 MiB"
assert chip[start:end] == last[start:end], "the chip's driver area is not the last flashed image"
assert new[:start] == last[:start] and new[end:] == last[end:], "the new image differs outside the driver area"
merged = chip[:start] + new[start:end] + chip[end:]
open("merged.rom", "wb").write(merged)
blocks = sum(merged[i:i + 4096] != chip[i:i + 4096] for i in range(start, end, 4096))
print(f"pre-flash check ok: chip area == last image, {blocks} blocks of 4 KiB will change")
EOF

systemctl stop bcmon
say "writing driver area"
"${FLASHROM[@]}" -l "$LAYOUT" --include dxe -w merged.rom > "$LOG" 2>&1
rc=$?
tail -3 "$LOG"
say "flashrom write exit status $rc"

"${FLASHROM[@]}" -r post_flash.rom > read_post.log 2>&1 || say "read-back failed"
if cmp -s post_flash.rom merged.rom; then
  cp merged.rom "$FINAL"
  say "FULL CHIP VERIFY OK, saved $FINAL"
  result=0
else
  say "FULL CHIP VERIFY FAILED: do not reboot"
  result=1
fi
systemctl start bcmon
exit $result
