import glob, re, uuid
for t in sorted(glob.glob("*.ifr.txt")):
    m = t.split(".0.0.")[0]
    d = open(m, "rb").read()
    for l in open(t, encoding="utf-8", errors="ignore"):
        x = re.match(r"\s*(0x[0-9A-F]+): FormSet Guid: ([0-9A-F-]+), Title: \"([^\"]*)\"", l)
        if not x:
            continue
        o = int(x.group(1), 16)
        n = d[o + 22] & 3
        cls = [str(uuid.UUID(bytes_le=d[o + 23 + 16 * i:o + 39 + 16 * i])).upper() for i in range(n)]
        print(f"{x.group(3)[:28]:28} @{o:#x} classes {cls}")
