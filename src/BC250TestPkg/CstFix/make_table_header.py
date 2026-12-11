#!/usr/bin/env python3
"""Turn a compiled ACPI table into CstTable.h.

Usage: make_table_header.py cstcom2.aml CstTable.h

Build the .aml first with:  iasl -p cstcom2 cstcom2.asl
"""

import sys


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    data = open(sys.argv[1], "rb").read()
    if data[:4] != b"SSDT" or int.from_bytes(data[4:8], "little") != len(data):
        sys.exit("error: not a complete SSDT")
    if sum(data) & 0xFF:
        sys.exit("error: table checksum is wrong")
    rows = []
    for start in range(0, len(data), 12):
        rows.append("  " + ", ".join(f"0x{b:02X}" for b in data[start : start + 12]))
    text = (
        "/** Compiled from cstcom2.asl by make_table_header.py. Do not edit by hand. **/\n"
        "#ifndef BC250_CST_TABLE_H_\n"
        "#define BC250_CST_TABLE_H_\n\n"
        f"STATIC UINT8  mCstTable[{len(data)}] = {{\n" + ",\n".join(rows) + "\n};\n\n"
        "#endif\n"
    )
    open(sys.argv[2], "w").write(text)
    print(f"wrote {sys.argv[2]}: {len(data)} bytes")


if __name__ == "__main__":
    main()
