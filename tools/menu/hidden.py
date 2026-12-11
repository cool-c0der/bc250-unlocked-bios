import re, sys
L = open(sys.argv[1], encoding="utf-8", errors="ignore").read().splitlines()
forms, refs, cur = {}, [], None
for i, l in enumerate(L):
    m = re.search(r'Form FormId: (0x[0-9A-F]+), Title: "([^"]*)"', l)
    if m:
        forms[int(m.group(1), 16)] = m.group(2); cur = m.group(2)
    m = re.search(r'Ref Prompt: "([^"]*)".*?FormId: (0x[0-9A-F]+)(, RefQuestionId.*FormSetGuid: ([0-9A-F-]+))?', l)
    if not m:
        continue
    depth, cond = l.count("\t"), ""
    for j in range(i - 1, max(i - 15, 0), -1):
        lj = L[j]
        if lj.count("\t") < depth and re.search(r"SuppressIf|GrayOutIf|DisableIf", lj):
            parts = []
            for x in L[j + 1:j + 5]:
                if re.search(r"Eq|True|False|Not|Get|And|Or", x) and "Prompt" not in x:
                    parts.append((x.split(": ", 1) + [x])[1].split("{")[0].strip())
            cond = lj.strip().split("{")[0].split(": ", 1)[-1].strip() + ": " + " ".join(parts)
            break
        if lj.count("\t") < depth and "Form FormId" in lj:
            break
    refs.append((cur, m.group(1), int(m.group(2), 16), m.group(4), cond))
refd = {r[2] for r in refs if not r[3]}
print("== links under conditions")
for r in refs:
    if r[4]:
        print(f"  [{r[0]}] -> '{r[1]}' form {r[2]:#x} {'set ' + r[3] if r[3] else ''} | {r[4][:110]}")
print("== pages never linked")
for k, v in forms.items():
    if k not in refd and k != 0x2710:
        print(f"  {k:#x} {v}")
