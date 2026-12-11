import sys, struct
sys.path.insert(0, sys.argv[2])
from hii import pe_sections
d = open(sys.argv[1], "rb").read()
for s in pe_sections(d): print(" ", s[0] or "(noname)", "VA", hex(s[1]), "VS", hex(s[2]), "raw", hex(s[3]), hex(s[4]))
o = int(sys.argv[3], 16)
for s in pe_sections(d):
    if s[3] <= o < s[3] + s[4]: print("formset op in section", s[0] or "(noname)")
