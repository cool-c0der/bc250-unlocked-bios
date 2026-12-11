import sys
sys.path.insert(0, sys.argv[2])
from hii import *
d = open(sys.argv[1], "rb").read()
pl, ln = find_pkglist(d, "7B59104A-C00D-4158-87FF-F04D6396A915")
print(f"pkglist @{pl:#x} len {ln:#x}")
forms = []; strs = []
for p, plen, t in packages(d, pl, ln):
    print(f"  pkg type {t:#x} @{p:#x} len {plen:#x}")
    if t == 2: forms.append((p, plen))
    if t == 4: strs.append((p, plen))
used = {}
for p, plen in forms:
    for k, v in string_refs(d, p, plen).items(): used.setdefault(k, []).extend(v)
for p, plen in strs:
    lang, s = strings(d, p, plen)
    unused = {k: v for k, v in s.items() if k not in used}
    print(f"lang {lang}: {len(s)} strings, {len(unused)} not referenced by IFR")
    if lang == "en-US":
        for k, (o, sz, txt) in unused.items():
            if any(w in txt for w in ("Debug", "DEBUG", "Demo", "SB ", "Options for", "Configuration")):
                print(f"   id {k:#06x} len {len(txt):3} {txt!r}")
