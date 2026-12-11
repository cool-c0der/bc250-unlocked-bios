"""Same-size renames inside every en-US HII string package of a module (pads with spaces).
Usage: rename_strings.py in.efi out.efi libdir 'Old=>New' ..."""
import struct, sys
sys.path.insert(0, sys.argv[3])
from hii import strings
d = bytearray(open(sys.argv[1], "rb").read())
pairs = [a.split("=>") for a in sys.argv[4:]]
found = {o: 0 for o, _ in pairs}
pos = 0
while True:
    i = d.find(b"en-US\0", pos)
    if i < 0: break
    pos = i + 1
    p = i - 46
    if p < 0 or d[p + 3] != 0x04: continue
    plen = struct.unpack_from("<I", d, p)[0] & 0xFFFFFF
    lang, smap = strings(d, p, plen)
    for sid, (off, size, txt) in smap.items():
        for old, new in pairs:
            if txt == old:
                assert len(new) <= len(old), (old, new)
                blk = b"\x14" + new.ljust(len(old)).encode("utf-16le") + b"\0\0"
                assert len(blk) == size
                d[off:off + size] = blk; found[old] += 1
                print(f"  id {sid:#06x}: {old!r} -> {new!r}")
missing = [o for o, n in found.items() if n == 0]
assert not missing, f"not found: {missing}"
open(sys.argv[2], "wb").write(d)
