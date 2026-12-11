import re, sys
L = open(sys.argv[1], encoding="utf-8", errors="ignore").read().splitlines()
want = {int(x, 16) for x in sys.argv[2:]}
cur = None
for l in L:
    m = re.search(r"Form FormId: (0x[0-9A-F]+), Title: \"([^\"]*)\"", l)
    if m:
        cur = int(m.group(1), 16)
        if cur in want: print(f"== {m.group(1)} {m.group(2)}")
        continue
    if cur in want:
        m = re.search(r"(OneOf|Numeric|CheckBox|Ref|Text|String|Action) Prompt: \"([^\"]*)\"(.*?VarOffset: (0x[0-9A-F]+))?", l)
        if m and m.group(2).strip():
            print(f"   {m.group(1):8} {m.group(2)[:50]:50} {('off ' + m.group(4)) if m.group(4) else ''}")
