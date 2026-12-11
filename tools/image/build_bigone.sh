#!/bin/bash
# build_bigone.sh : build the public drivers of RescueMei's nine-driver BC-250 set on the board.
#
# Runs each driver's own build_ffs.sh one after another, sharing the EDK2 checkout that is
# already cached on the board, and collects the .efi/.ffs files in Build/Output. The private
# SMU-Governor driver is not part of this list. One log per driver: build-<name>.log.
set -u
ROOT=/root/bios/bigone
CACHE=/root/bios/smu-patch/.cache
OUT=$ROOT/Build/Output
DRIVERS="SMU-Unlock Cold-Boot Driver-Info Core-Unlock CU-Unlock Menu-Driver SMU-Patch ACPI-Driver"

mkdir -p "$OUT"
failed=0
for name in $DRIVERS; do
  dir=$ROOT/BC250-DXEv3-$name
  [ -e "$dir/.cache" ] || ln -s "$CACHE" "$dir/.cache"
  (cd "$dir" && CONTAINER_ENGINE=podman-ca ./build_ffs.sh) > "$ROOT/build-$name.log" 2>&1
  rc=$?
  [ $rc -eq 0 ] || failed=1
  echo "$name: exit $rc, output: $(ls "$dir/Build/Output" 2>/dev/null | tr '\n' ' ')"
  cp -f "$dir"/Build/Output/*.ffs "$dir"/Build/Output/*.efi "$OUT"/ 2>/dev/null
done
exit $failed
