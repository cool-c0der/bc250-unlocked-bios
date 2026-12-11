"""Rebuild the BC-250 AMI Setup menu: reorder Advanced, add an AMD CBS page, professional names.
Grows the HII package list at the end of .rsrc and relocates .reloc. Usage: build_setup.py in.efi out.efi libdir"""
import struct, sys, uuid
sys.path.insert(0, sys.argv[3])
from hii import *

SETUP = "7B59104A-C00D-4158-87FF-F04D6396A915"
CBS = uuid.UUID("B04535E3-3004-4946-9EB7-149428983053").bytes_le
CBS_FORM = 0x2900

src = open(sys.argv[1], "rb").read()
d = bytearray(src)
pl, ln = find_pkglist(d, SETUP)
pk = list(packages(d, pl, ln))
assert [t for _, _, t in pk] == [2, 4, 0xDF]
(fp, fl, _), (sp, sl, _), _ = pk

# ---------- strings: append new ones before the END block
lang, smap = strings(d, sp, sl)
assert lang == "en-US"
hdrsize = struct.unpack_from("<I", d, sp + 4)[0]
# find END block and the next free string id
q, sid = sp + hdrsize, 1
while True:
    bt = d[q]
    if bt == 0x00: end_blk = q; break
    if bt == 0x14:
        e = q + 1
        while d[e:e + 2] != b"\0\0": e += 2
        q = e + 2; sid += 1
    elif bt == 0x20: sid += d[q + 1]; q += 2
    elif bt == 0x21: sid += struct.unpack_from("<H", d, q + 1)[0]; q += 3
    else: raise SystemExit(f"block {bt:#x}")
next_id = sid
new_strings = []
def S(text):
    global next_id
    for i, t in new_strings:
        if t == text: return i
    i = next_id; next_id += 1; new_strings.append((i, text)); return i
EMPTY = 2
assert smap[EMPTY][2] == "", smap.get(EMPTY)

# ---------- IFR helpers
ops = list(ifr_ops(d, fp, fl))
def u16(o): return struct.unpack_from("<H", d, o)[0]
def op_bytes(q, l): return bytearray(d[q:q + l])
def ref_by_form(fid, fs=None):
    hits = [(q, l) for q, op, l in ops if op == 0x0F and struct.unpack_from("<H", d, q + 13)[0] == fid
            and (fs is None or (l == 33 and bytes(d[q + 17:q + 33]) == fs))]
    assert len(hits) == 1, (hex(fid), hits); return hits[0]
def form_span(fid):
    """byte range of a whole form (Form op .. its End)"""
    start = None; depth = 0
    for q, op, l in ops:
        if start is None:
            if op == 0x01 and u16(q + 2) == fid: start = q; depth = 0
            else: continue
        if d[q + 1] & 0x80: depth += 1
        if op == 0x29:
            depth -= 1
            if depth == 0: return start, q + l
    raise KeyError(hex(fid))
def setp(b, off, v): struct.pack_into("<H", b, off, v)

def REF1(prompt, help_, qid, form):
    return struct.pack("<BBHHHHHBH", 0x0F, 15, prompt, help_, qid, 0, 0xFFFF, 0, form)
def REF3(prompt, help_, qid, form, fsguid):
    return struct.pack("<BBHHHHHBHH", 0x0F, 33, prompt, help_, qid, 0, 0xFFFF, 0, form, 0) + fsguid
def SUBTITLE(prompt):
    return struct.pack("<BBHHB", 0x02, 0x87, prompt, EMPTY, 0) + b"\x29\x02"
END = b"\x29\x02"

# existing Advanced entries (original op bytes, retitled where needed)
def ref(fid, fs=None, prompt=None, help_=None):
    q, l = ref_by_form(fid, fs); b = op_bytes(q, l)
    if prompt is not None: setp(b, 2, S(prompt))
    if help_ is not None: setp(b, 4, S(help_))
    return bytes(b)
SIO = uuid.UUID("941BC855-BF7E-4FCB-882F-7AEAD15C9D47").bytes_le
NVME = uuid.UUID("5E39CF2E-6712-45AB-84C4-35D3C6A3686D").bytes_le

adv_start, adv_end = form_span(0x2712)
# keep the two firmware-driven conditional blocks (self ref + Driver Health) exactly as they were
cond = bytes(d[0x101f9 - 0 if False else adv_start + 6 + 15: adv_start + 6 + 15 + (0x1022f - 0x101f9)])
assert cond[:2] == b"\x0a\x82" and cond[-2:] == END, cond[:4].hex()
adv = bytearray(d[adv_start:adv_start + 6])
adv += cond
adv += ref(0x2858, help_="Processor power management, P-state and feature settings")
adv += ref(0x285A, prompt="Virtualization", help_="AMD-V (SVM) and IOMMU settings")
adv += SUBTITLE(EMPTY)
adv += ref(0x2860)
adv += ref(0x28DD, help_="SATA controller and device settings")
adv += ref(0x1, NVME)
adv += ref(0x286A)
adv += ref(0x2865)
adv += ref(0x1, SIO, prompt="Super I/O Configuration", help_="Serial port and PS/2 controller settings")
adv += SUBTITLE(EMPTY)
adv += ref(0x271D)
adv += ref(0x2856)
adv += ref(0x28EA, help_="Board voltage settings")
adv += SUBTITLE(EMPTY)
adv += ref(0x2717, help_="AMD firmware component versions")
adv += ref(0x271C, help_="Platform Security Processor firmware versions")
adv += END

# Virtualization page: its heading said "CPU Configuration"
v_start, v_end = form_span(0x285A)
virt = bytearray(d[v_start:v_end])
setp(virt, 4, S("Virtualization"))
assert virt[6] == 0x02 and u16(v_start + 8) == 0x68
setp(virt, 8, S("Virtualization"))

# ---------- new AMD CBS page in the Setup formset (links straight into CBS pages)
qid = 0x2900
def cbs(form, prompt, help_):
    global qid
    qid += 1
    return REF3(S(prompt), S(help_), qid, form, CBS)
page = bytearray(struct.pack("<BBHH", 0x01, 0x86, CBS_FORM, S("AMD CBS")))
page += SUBTITLE(S("AMD Common BIOS Settings"))
page += SUBTITLE(S("Debug options can prevent the system from booting."))
page += SUBTITLE(S("Clear CMOS to restore defaults."))
for group, items in [
    ("Graphics", [(0x7010, "UMA Frame Buffer Configuration", "Integrated graphics memory size and mode")]),
    ("Processor", [(0x7001, "CPU Options", "Core count, boost and C-state control"),
                   (0x700C, "CPU Debug Options", "Low-level processor controls")]),
    ("Memory", [(0x702C, "DRAM Timings", "GDDR6 primary timing overrides"),
                (0x7030, "DRAM Controller and Power", "GDDR6 controller, power-down and RAS options"),
                (0x7029, "DRAM Memory Mapping", "Memory hole and address mapping"),
                (0x702E, "Memory Debug Options", "GDDR6 timing, training and diagnostic controls")]),
    ("Data Fabric", [(0x7003, "Data Fabric Options", "Fabric clock and power options"),
                     (0x7004, "Data Fabric Debug Options", "Low-level fabric controls")]),
    ("NBIO and PCIe", [(0x7005, "NBIO Options", "Graphics, PCIe and USB controller options"),
                       (0x7006, "NBIO Debug Options", "PCIe link, equalization and PMM controls")]),
    ("Power Management", [(0x703E, "SMU Features", "Enable or disable individual SMU power features"),
                          (0x703F, "SMU Debug Options", "Power limits, clocks and voltage tuning")]),
    ("System", [(0x700A, "SoC Debug Options", "Low-level SoC register controls"),
                (0x702B, "Security", "Memory security options")]),
]:
    page += SUBTITLE(EMPTY)
    page += SUBTITLE(S(group))
    for f, p, h in items:
        page += cbs(f, p, h)
page += END

# ---------- assemble new form package
body = bytearray(d[fp + 4:fp + fl])          # ops only
base = fp + 4
def rel(x): return x - base
# replace Advanced and Virtualization forms (Virtualization comes later in the stream)
assert adv_end <= v_start
body = body[:rel(adv_start)] + adv + body[rel(adv_end):rel(v_start)] + virt + body[rel(v_end):]
# root form: hidden Chipset ref -> AMD CBS page (keeps tab bookkeeping consistent)
root_ref = bytes.fromhex("0f0f1e00020003000000ffff001327")
i = body.find(root_ref); assert i > 0 and body.find(root_ref, i + 1) == -1
body[i + 2:i + 4] = struct.pack("<H", S("AMD CBS")); body[i + 13:i + 15] = struct.pack("<H", CBS_FORM)
# new page goes before the FormSet's closing End (last op)
assert body[-2:] == END
body = body[:-2] + page + END
form_pkg = struct.pack("<I", ((len(body) + 4) & 0xFFFFFF) | (0x02 << 24)) + body

# ---------- string package
add = bytearray()
expect = (struct.unpack_from("<I", d, sp)[0] & 0xFFFFFF)
for i, t in sorted(new_strings):
    add += b"\x14" + t.encode("utf-16le") + b"\0\0"
str_body = bytearray(d[sp:end_blk]) + add + bytearray(d[end_blk:sp + sl])
struct.pack_into("<I", str_body, 0, (len(str_body) & 0xFFFFFF) | (0x04 << 24))
assert next_id - len(new_strings) == sid

pkgs = form_pkg + bytes(str_body) + struct.pack("<I", 4 | (0xDF << 24))
new_pl = bytes(d[pl:pl + 16]) + struct.pack("<I", 20 + len(pkgs)) + pkgs

# ---------- rebuild PE: grow .rsrc in place, move .reloc after it
pe = struct.unpack_from("<I", d, 0x3C)[0]
nsec = struct.unpack_from("<H", d, pe + 6)[0]; optsz = struct.unpack_from("<H", d, pe + 20)[0]
opt = pe + 24; sect = opt + optsz
salign = struct.unpack_from("<I", d, opt + 32)[0]; falign = struct.unpack_from("<I", d, opt + 36)[0]
assert salign == falign == 0x20
def al(x): return (x + 0x1F) & ~0x1F
names = [d[sect + 40 * k:sect + 40 * k + 8].rstrip(b"\0") for k in range(nsec)]
ir, il = names.index(b".rsrc"), names.index(b".reloc")
assert il == nsec - 1 and ir == nsec - 2
r_va, r_raw = struct.unpack_from("<I", d, sect + 40 * ir + 12)[0], struct.unpack_from("<I", d, sect + 40 * ir + 20)[0]
assert r_va == r_raw
l_va, l_vs = struct.unpack_from("<I", d, sect + 40 * il + 12)[0], struct.unpack_from("<I", d, sect + 40 * il + 8)[0]
reloc = bytes(d[l_va:l_va + struct.unpack_from("<I", d, sect + 40 * il + 16)[0]])
rsrc_head = bytes(d[r_va:pl])                  # resource directory etc. before the package list
new_rsrc = rsrc_head + new_pl
new_rvs = len(new_rsrc); new_rraw = al(new_rvs)
new_lva = al(r_va + new_rvs)
out = bytearray(d[:r_va]) + new_rsrc + b"\0" * (new_rraw - new_rvs)
assert len(out) == new_lva
out += reloc
grow = len(out) - len(d)
# section headers
struct.pack_into("<II", out, sect + 40 * ir + 8, new_rvs, r_va)
struct.pack_into("<II", out, sect + 40 * ir + 16, new_rraw, r_raw)
struct.pack_into("<II", out, sect + 40 * il + 8, l_vs, new_lva)
struct.pack_into("<I", out, sect + 40 * il + 20, new_lva)
# optional header: SizeOfInitializedData(+8), SizeOfImage(+56), data dirs (PE32+: +112)
struct.pack_into("<I", out, opt + 8, struct.unpack_from("<I", d, opt + 8)[0] + (new_rraw - struct.unpack_from("<I", d, sect + 40 * ir + 16)[0]))
struct.pack_into("<I", out, opt + 56, al(new_lva + l_vs))
dd = opt + 112
struct.pack_into("<II", out, dd + 8 * 2, r_va, new_rvs)        # resource dir
struct.pack_into("<I", out, dd + 8 * 5, new_lva)                 # base reloc
struct.pack_into("<I", out, opt + 64, 0)                         # checksum unused
# resource data entry pointing at the package list
ent = None
for o in range(r_va, pl, 4):
    if struct.unpack_from("<II", d, o) == (pl, ln): ent = o
assert ent is not None
struct.pack_into("<I", out, ent + 4, len(new_pl))
open(sys.argv[2], "wb").write(out)
print(f"ok: +{len(new_strings)} strings, form {fl}->{len(form_pkg)} bytes, image {len(d)}->{len(out)}")
