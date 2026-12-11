#!/usr/bin/env python3
"""Offline checks for an image made by add_driver_image.sh. Exits non-zero on
the first failed check.

Usage: check_driver_image.py BASE.rom NEW.rom INNER_NEW.bin DRIVER.efi BASE.report NEW.report

Checks:
  1. Same size; every changed byte lies inside the driver area.
  2. The compressed section in NEW, unpacked here with Python's own LZMA
     (not the tool that packed it), contains INNER_NEW byte for byte.
  3. INNER_NEW contains the tested driver binary byte for byte.
  4. The structure reports differ only by added lines.
  5. Lists which firmware file holds each copy of the SMU-unlock protocol
     GUID, so the new driver's dependency can be seen to be satisfied.
"""

import lzma
import struct
import sys
import uuid

AREA_START, AREA_END = 0x00AE0000, 0x00DFFFFF
LZMA_SECTION_GUID = uuid.UUID("EE4E5898-3914-4259-9D6E-DC7BD79403CF").bytes_le
SMU_UNLOCK_PROTOCOL = uuid.UUID("A7C3D5E1-94B2-4C6D-8F1A-3B5D7E9C2F68").bytes_le


def fail(message):
    print(f"FAIL: {message}")
    sys.exit(1)


def check_diff(base, new):
    if len(base) != len(new) or len(new) != 0x1000000:
        fail(f"sizes differ or are not 16 MB: {len(base)} / {len(new)}")
    changed = [i for i in range(len(new)) if base[i] != new[i]]
    if not changed:
        fail("the new image is identical to the base image")
    first, last = changed[0], changed[-1]
    if first < AREA_START or last > AREA_END:
        fail(f"changes outside the driver area: 0x{first:X}..0x{last:X}")
    print(f"ok 1: {len(changed)} bytes changed, all inside 0x{first:X}..0x{last:X}")


def unpack_inner(new):
    area = new[AREA_START : AREA_END + 1]
    pos = area.find(LZMA_SECTION_GUID)
    if pos < 0 or area.find(LZMA_SECTION_GUID, pos + 1) >= 0:
        fail("expected exactly one compressed section in the driver area")
    data_offset = struct.unpack_from("<H", area, pos + 16)[0]
    header = pos - 4
    if area[header + 3] != 0x02:
        header = pos - 8
        if area[header + 3] != 0x02:
            fail("compressed section header not recognised")
    packed = area[header + data_offset :]
    try:
        return lzma.LZMADecompressor(format=lzma.FORMAT_ALONE).decompress(packed)
    except lzma.LZMAError as error:
        fail(f"independent LZMA unpack failed: {error}")


def walk_files(volume):
    """Yield (offset, size, guid) for every file in a firmware volume."""
    header_length = struct.unpack_from("<H", volume, 0x30)[0]
    ext_offset = struct.unpack_from("<H", volume, 0x34)[0]
    pos = header_length
    if ext_offset:
        pos = ext_offset + struct.unpack_from("<I", volume, ext_offset + 16)[0]
    pos = (pos + 7) & ~7
    while pos + 24 <= len(volume):
        head = volume[pos : pos + 24]
        if head == b"\xff" * 24:
            return
        size = int.from_bytes(head[20:23], "little")
        if head[19] & 0x01:
            size = struct.unpack_from("<Q", volume, pos + 24)[0]
        if size < 24:
            fail(f"bad file size at 0x{pos:X} in the inner volume")
        yield pos, size, uuid.UUID(bytes_le=bytes(head[:16]))
        pos = (pos + size + 7) & ~7


def main():
    if len(sys.argv) != 7:
        sys.exit(__doc__)
    base, new, inner, efi = (open(p, "rb").read() for p in sys.argv[1:5])
    base_report = open(sys.argv[5], errors="replace").read().splitlines()
    new_report = open(sys.argv[6], errors="replace").read().splitlines()

    check_diff(base, new)

    unpacked = unpack_inner(new)
    if inner not in unpacked:
        fail("the unpacked section does not contain the new inner volume")
    print(
        f"ok 2: independent unpack gives {len(unpacked)} bytes and contains the inner volume ({len(inner)} bytes)"
    )

    if inner.count(efi) != 1:
        fail(f"tested driver binary found {inner.count(efi)} times in the inner volume")
    print(
        f"ok 3: tested driver binary ({len(efi)} bytes) is inside the inner volume, once"
    )

    def names(lines):
        return [
            line.split("|")[-1].strip() + "|" + line.split("|")[0].strip()
            for line in lines
            if "|" in line
        ]

    old_names, new_names = names(base_report), names(new_report)
    missing = [n for n in set(old_names) if old_names.count(n) > new_names.count(n)]
    added = [n for n in set(new_names) if new_names.count(n) > old_names.count(n)]
    if missing:
        fail(f"entries missing from the new image: {sorted(missing)[:5]}")
    print(f"ok 4: no entry lost; added: {sorted(added)}")

    files = list(walk_files(inner))
    start = 0
    while True:
        hit = inner.find(SMU_UNLOCK_PROTOCOL, start)
        if hit < 0:
            break
        owner = next((f for f in files if f[0] <= hit < f[0] + f[1]), None)
        where = (
            f"file {str(owner[2]).upper()} +0x{hit - owner[0]:X} of 0x{owner[1]:X}"
            if owner
            else "outside any file"
        )
        print(f"info 5: SMU-unlock protocol GUID at 0x{hit:X}: {where}")
        start = hit + 1
    print(f"inner volume holds {len(files)} files")
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
