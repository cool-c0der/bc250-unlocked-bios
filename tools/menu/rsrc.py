import sys, struct
sys.path.insert(0, sys.argv[2])
from hii import *
d = open(sys.argv[1], "rb").read()
secs = pe_sections(d)
r = [s for s in secs if s[0] == ".rsrc"][0]
pl, ln = find_pkglist(d, "7B59104A-C00D-4158-87FF-F04D6396A915")
print("rsrc VA", hex(r[1]), "pkglist", hex(pl), "len", hex(ln), "end", hex(pl + ln), "rsrc end", hex(r[1] + r[2]))
def walk(off, depth):
    base = r[3]
    nnamed, nid = struct.unpack_from("<HH", d, base + off + 12)
    for i in range(nnamed + nid):
        name, ptr = struct.unpack_from("<II", d, base + off + 16 + 8 * i)
        if name & 0x80000000:
            so = base + (name & 0x7FFFFFFF); slen = struct.unpack_from("<H", d, so)[0]
            nm = d[so + 2:so + 2 + 2 * slen].decode("utf-16le")
        else:
            nm = hex(name)
        if ptr & 0x80000000:
            print("  " * depth + f"dir {nm}"); walk(ptr & 0x7FFFFFFF, depth + 1)
        else:
            rva, size = struct.unpack_from("<II", d, base + ptr)
            print("  " * depth + f"data {nm} entry@{base+ptr:#x} rva {rva:#x} size {size:#x}")
walk(0, 0)
