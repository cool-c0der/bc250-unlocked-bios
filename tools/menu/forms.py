import re, sys
L = open(sys.argv[1], encoding="utf-8", errors="ignore").read().splitlines()
forms, links, cur, items = {}, {}, None, {}
for l in L:
    m = re.search(r'Form FormId: (0x[0-9A-F]+), Title: "([^"]*)"', l)
    if m:
        cur = int(m.group(1), 16); forms[cur] = m.group(2); items[cur] = 0; continue
    m = re.search(r'Ref Prompt: "([^"]*)".*?FormId: (0x[0-9A-F]+)', l)
    if m and cur is not None:
        links.setdefault(int(m.group(2), 16), []).append(cur)
    if re.search(r"(OneOf|Numeric|CheckBox|String) Prompt", l) and cur is not None:
        items[cur] += 1
def tree(f, d=0, seen=set()):
    if f in seen: return
    seen.add(f)
    print("  " * d + f"{f:#x} {forms.get(f,'?')} ({items.get(f,0)} settings)")
    kids = [k for k, v in links.items() if f in v]
    for k in sorted(kids): tree(k, d + 1, seen)
roots = [f for f in forms if f not in links]
for r in roots: tree(r)
