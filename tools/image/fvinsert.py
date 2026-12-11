#!/usr/bin/env python3
"""Append one FFS file to the free space at the end of a UEFI firmware volume (FFSv2).

Usage: fvinsert.py VOLUME.bin FILE.ffs OUT.bin

VOLUME.bin is a raw firmware volume (it starts with the volume header). FILE.ffs is a complete
FFS file as written by GenFfs. Nothing already in the volume is moved or changed: the new file
goes after the last existing file, on an 8-byte boundary, into space that must still be erased.
The script refuses to write if the volume does not parse cleanly, the file's GUID is already
present, the file's checksums are wrong, or the space is too small.
"""

import struct
import sys
import uuid

FVH_SIGNATURE = b"_FVH"
ERASE_POLARITY = 0x00000800
FILE_HEADER = 24
STATE_VALID = (
    0x07  # header construction, header valid and data valid, as GenFfs leaves it
)
PAD_TYPE = 0xF0


def fail(message):
    sys.exit(f"fvinsert: {message}")


def guid_text(raw):
    return str(uuid.UUID(bytes_le=bytes(raw))).upper()


def checksum8(data):
    return (0x100 - sum(data)) & 0xFF


def file_size(header):
    return header[20] | header[21] << 8 | header[22] << 16


def check_ffs(blob):
    """Validate a stand-alone FFS file and return its GUID."""
    if len(blob) < FILE_HEADER:
        fail("the FFS file is shorter than a file header")
    size = file_size(blob)
    if size != len(blob):
        fail(f"the FFS header says {size} bytes but the file has {len(blob)}")
    if blob[19] & 0x01:
        fail("large (FFSv3) files are not supported")
    header = bytearray(blob[:FILE_HEADER])
    stored_header, stored_file = header[16], header[17]
    header[16] = header[17] = header[23] = 0
    if checksum8(header) != stored_header:
        fail("the FFS header checksum is wrong")
    if blob[19] & 0x40:
        if checksum8(blob[FILE_HEADER:]) != stored_file:
            fail("the FFS data checksum is wrong")
    elif stored_file != 0xAA:
        fail("the FFS file checksum byte should be 0xAA")
    if blob[23] != STATE_VALID:
        fail(f"unexpected FFS state 0x{blob[23]:02X}, expected 0x{STATE_VALID:02X}")
    return guid_text(blob[:16])


def parse_volume(volume):
    """Return (erase byte, offset after the last file, list of (guid, type, size))."""
    if volume[0x28:0x2C] != FVH_SIGNATURE:
        fail("the volume has no _FVH signature")
    (length,) = struct.unpack_from("<Q", volume, 0x20)
    attributes, header_length = struct.unpack_from("<IH", volume, 0x2C)
    (ext_offset,) = struct.unpack_from("<H", volume, 0x34)
    if length != len(volume):
        fail(f"the volume header says {length} bytes but the image has {len(volume)}")
    if sum(struct.unpack_from(f"<{header_length // 2}H", volume, 0)) & 0xFFFF:
        fail("the volume header checksum is wrong")
    erase = 0xFF if attributes & ERASE_POLARITY else 0x00
    offset = header_length
    if ext_offset:
        (ext_size,) = struct.unpack_from("<I", volume, ext_offset + 16)
        offset = ext_offset + ext_size
    offset = (offset + 7) & ~7
    files = []
    while offset + FILE_HEADER <= length:
        header = volume[offset : offset + FILE_HEADER]
        if all(byte == erase for byte in header):
            break
        size = file_size(header)
        if size < FILE_HEADER or offset + size > length:
            fail(f"bad file size 0x{size:X} at offset 0x{offset:X}")
        files.append((guid_text(header[:16]), header[18], size))
        offset = (offset + size + 7) & ~7
    if any(byte != erase for byte in volume[offset:]):
        fail(f"the space after offset 0x{offset:X} is not erased")
    return erase, offset, files


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    volume = bytearray(open(sys.argv[1], "rb").read())
    blob = bytearray(open(sys.argv[2], "rb").read())
    guid = check_ffs(blob)
    erase, offset, files = parse_volume(volume)
    if any(existing == guid for existing, _, _ in files):
        fail(f"a file with GUID {guid} is already in the volume")
    free = len(volume) - offset
    if len(blob) + FILE_HEADER > free:
        fail(f"need {len(blob)} bytes but only {free} are free")
    if erase == 0xFF:
        blob[23] = ~STATE_VALID & 0xFF
    volume[offset : offset + len(blob)] = blob
    _, end, after = parse_volume(volume)
    if len(after) != len(files) + 1 or after[-1][0] != guid:
        fail("the volume does not parse correctly after the insert")
    open(sys.argv[3], "wb").write(volume)
    print(
        f"inserted {guid} ({len(blob)} bytes) at 0x{offset:X}; "
        f"{len(files)} -> {len(after)} files, {len(volume) - end} bytes still free"
    )



if __name__ == "__main__":
    main()
