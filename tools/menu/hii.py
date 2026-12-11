"""Minimal HII parser/editor for an AMI Setup PE: locate the package list in .rsrc,
walk the IFR and en-US string packages, report string usage, and apply same-size edits."""
import struct, sys, uuid

def pe_sections(d):
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    n = struct.unpack_from("<H", d, pe + 6)[0]
    opt = struct.unpack_from("<H", d, pe + 20)[0]
    s = pe + 24 + opt
    out = []
    for i in range(n):
        name = d[s:s + 8].rstrip(b"\0").decode(errors="ignore")
        vs, va, rs, rp = struct.unpack_from("<IIII", d, s + 8)
        out.append((name, va, vs, rp, rs))
        s += 40
    return out

def find_pkglist(d, formset_guid):
    """Package list = GUID(16) + Length(u32) + packages. Find by scanning .rsrc for a header
    whose first package is a form/strings package and that contains the formset opcode."""
    for name, va, vs, rp, rs in pe_sections(d):
        if name != ".rsrc":
            continue
        fs = uuid.UUID(formset_guid).bytes_le
        fpos = d.find(b"\x0e", rp)
        target = d.find(fs, rp, rp + rs)
        for o in range(rp, rp + rs - 24, 4):
            ln = struct.unpack_from("<I", d, o + 16)[0]
            if 24 < ln <= rs and o < target < o + ln:
                p = o + 20
                ok = True
                while p < o + ln:
                    hdr = struct.unpack_from("<I", d, p)[0]
                    plen, ptype = hdr & 0xFFFFFF, hdr >> 24
                    if plen < 4 or p + plen > o + ln:
                        ok = False; break
                    if ptype == 0xDF:
                        break
                    p += plen
                if ok and p < o + ln and (struct.unpack_from("<I", d, p)[0] >> 24) == 0xDF:
                    return o, ln
    raise SystemExit("package list not found")

def packages(d, pl, ln):
    p = pl + 20
    while p < pl + ln:
        hdr = struct.unpack_from("<I", d, p)[0]
        plen, ptype = hdr & 0xFFFFFF, hdr >> 24
        yield p, plen, ptype
        if ptype == 0xDF:
            return
        p += plen

def strings(d, p, plen):
    hdrsize = struct.unpack_from("<I", d, p + 4)[0]
    lang_end = d.find(b"\0", p + 46)
    lang = d[p + 46:lang_end].decode()
    q = p + hdrsize
    sid = 1
    out = {}
    while q < p + plen:
        bt = d[q]
        if bt == 0x00:
            break
        if bt == 0x14:  # STRING_UCS2
            e = q + 1
            while d[e:e + 2] != b"\0\0":
                e += 2
            out[sid] = (q, e + 2 - q, d[q + 1:e].decode("utf-16le"))
            sid += 1; q = e + 2
        elif bt == 0x15:  # STRING_UCS2_FONT
            e = q + 2
            while d[e:e + 2] != b"\0\0":
                e += 2
            out[sid] = (q, e + 2 - q, d[q + 2:e].decode("utf-16le")); sid += 1; q = e + 2
        elif bt == 0x20:  # SKIP1
            sid += d[q + 1]; q += 2
        elif bt == 0x21:  # SKIP2
            sid += struct.unpack_from("<H", d, q + 1)[0]; q += 3
        elif bt == 0x30:  # EXT1
            q += d[q + 2]
        elif bt == 0x31:
            q += struct.unpack_from("<H", d, q + 2)[0]
        elif bt == 0x32:
            q += struct.unpack_from("<I", d, q + 2)[0]
        else:
            raise SystemExit(f"unsupported string block {bt:#x} at {q:#x}")
    return lang, out

STMT = {0x02, 0x03, 0x05, 0x06, 0x07, 0x08, 0x0C, 0x0D, 0x0F, 0x1A, 0x1B, 0x1C, 0x23}

def ifr_ops(d, p, plen):
    q = p + 4
    while q < p + plen:
        op, l = d[q], d[q + 1] & 0x7F
        if l < 2:
            break
        yield q, op, l
        q += l

def string_refs(d, p, plen):
    used = {}
    for q, op, l in ifr_ops(d, p, plen):
        ids = []
        if op in STMT:
            ids += [struct.unpack_from("<H", d, q + 2)[0], struct.unpack_from("<H", d, q + 4)[0]]
            if op == 0x03 and l >= 8:
                ids.append(struct.unpack_from("<H", d, q + 6)[0])
        elif op == 0x01:
            ids.append(struct.unpack_from("<H", d, q + 4)[0])
        elif op == 0x0E:
            ids += [struct.unpack_from("<H", d, q + 18)[0], struct.unpack_from("<H", d, q + 20)[0]]
        elif op == 0x09:
            ids.append(struct.unpack_from("<H", d, q + 2)[0])
        elif op == 0x5C:  # DefaultStore name
            ids.append(struct.unpack_from("<H", d, q + 2)[0])
        for i in ids:
            used.setdefault(i, []).append(q)
    return used
