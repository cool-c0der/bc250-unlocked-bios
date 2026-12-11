"""Apply the BC-250 Setup menu edits (same-size, in place) and write a new PE."""
import struct, sys, uuid
sys.path.insert(0, sys.argv[3])
from hii import *

src, dst = sys.argv[1], sys.argv[2]
d = bytearray(open(src, "rb").read())
pl, ln = find_pkglist(d, "7B59104A-C00D-4158-87FF-F04D6396A915")
pk = list(packages(d, pl, ln))
form_p, form_len = next((p, l) for p, l, t in pk if t == 2)
str_p, str_len = next((p, l) for p, l, t in pk if t == 4)
CBS = uuid.UUID("B04535E3-3004-4946-9EB7-149428983053").bytes_le
SIO = uuid.UUID("941BC855-BF7E-4FCB-882F-7AEAD15C9D47").bytes_le

# ---- strings: (id, expected old text, new text)
STR = [
    (0x018C, "SB Debug Configuration", "AMD CBS"),
    (0x018D, "Options for SB Debug Features", "AMD Common BIOS Settings"),
    (0x024B, "SB GPP DEBUG Configuration", "CPU Power Management"),
    (0x024C, "Options for SB GPP DEBUG Configuration", "P-state, C-state and boost controls"),
    (0x024D, "SB GEC DEBUG Configuration", "USB Controller Mode"),
    (0x024E, "Options for SB GEC DEBUG Configuration", "USB controller operating mode"),
]
lang, smap = strings(d, str_p, str_len)
assert lang == "en-US"
used = string_refs(d, form_p, form_len)
for sid, old, new in STR:
    off, size, txt = smap[sid]
    assert txt == old, (hex(sid), txt)
    assert sid not in used, f"string {sid:#x} is referenced"
    assert len(new) <= len(old), (new, old)
    blk = b"\x14" + new.ljust(len(old)).encode("utf-16le") + b"\0\0"  # pad with spaces: same size
    assert len(blk) == size
    d[off:off + size] = blk

# ---- IFR
ops = list(ifr_ops(d, form_p, form_len))
def u16(o): return struct.unpack_from("<H", d, o)[0]
def put16(o, v): struct.pack_into("<H", d, o, v)

def ref_target(q, op, l):
    if op != 0x0F: return None
    fid = u16(q + 13)
    fs = bytes(d[q + 17:q + 33]) if l >= 33 else None
    return fid, fs

def find_ref(fid, fs=None):
    hits = [(i, q, l) for i, (q, op, l) in enumerate(ops) if op == 0x0F and ref_target(q, op, l)[0] == fid
            and (fs is None or ref_target(q, op, l)[1] == fs)]
    assert len(hits) == 1, (hex(fid), hits)
    return hits[0]

def unsuppress(i):
    # walk back to the enclosing SuppressIf; its condition must be a bare True
    j = i - 1
    while ops[j][1] == 0x0F: j -= 1
    q, op, l = ops[j]
    assert op == 0x46, f"expected True before ref, got {op:#x}"
    assert ops[j - 1][1] == 0x0A, "expected SuppressIf"
    d[q] = 0x47  # True -> False

def form_title(fid, sid):
    hits = [q for q, op, l in ops if op == 0x01 and u16(q + 2) == fid]
    assert len(hits) == 1
    put16(hits[0] + 4, sid)

# AMD CBS: reuse the hidden SIO link slot
i, q, l = find_ref(0x1, SIO)
assert l == 33
put16(q + 2, 0x018C); put16(q + 4, 0x018D); put16(q + 13, 0x7000)
d[q + 17:q + 33] = CBS
unsuppress(i)
# PSP Firmware Version
i, q, l = find_ref(0x271C); unsuppress(i)
# CPU Power Management (hidden AMI CPU page)
i, q, l = find_ref(0x2858); put16(q + 2, 0x024B); put16(q + 4, 0x024C); unsuppress(i); form_title(0x2858, 0x024B)
# Advanced CPU Settings + USB Controller Mode share one SuppressIf
i, q, l = find_ref(0x28DC); put16(q + 2, 0x024D); put16(q + 4, 0x024E); form_title(0x28DC, 0x024D)
i, q, l = find_ref(0x28DB); unsuppress(i)

open(dst, "wb").write(d)
print("ok", len(d))
