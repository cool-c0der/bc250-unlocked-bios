import sys, struct
sys.path.insert(0, sys.argv[2])
from hii import *
d = open(sys.argv[1], "rb").read()
pl, ln = find_pkglist(d, "7B59104A-C00D-4158-87FF-F04D6396A915")
fp, fl = next((p, l) for p, l, t in packages(d, pl, ln) if t == 2)
ops = list(ifr_ops(d, fp, fl))
qids, fids = set(), set()
for q, op, l in ops:
    if op in (0x05, 0x06, 0x07, 0x0F, 0x1C, 0x08, 0x0C, 0x23, 0x1A, 0x1B, 0x0D): qids.add(struct.unpack_from("<H", d, q + 6)[0])
    if op == 0x01: fids.add(struct.unpack_from("<H", d, q + 2)[0])
print("max qid", hex(max(qids)), "formids", sorted(hex(x) for x in fids)[:3], "...", hex(max(fids)))
def dump(fid):
    on = False; depth = 0
    for q, op, l in ops:
        if op == 0x01 and struct.unpack_from("<H", d, q + 2)[0] == fid: on = True; depth = 0
        if on:
            print(f"  {q:#x} op {op:#04x} len {l} scope {d[q+1]>>7} {d[q:q+min(l,20)].hex()}")
            if d[q + 1] & 0x80: depth += 1
            if op == 0x29:
                depth -= 1
                if depth == 0: return
for f in map(lambda x: int(x, 16), sys.argv[3:]): print(f"== form {f:#x}"); dump(f)
