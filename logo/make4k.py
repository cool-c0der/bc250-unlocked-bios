import sys
from PIL import Image, ImageDraw, ImageFont
W,H=3840,2160
im=Image.open('site/hero1.jpg').convert('RGB')
w,h=im.size; nh=int(w*9/16); y0=int((h-nh)*0.55)
im=im.crop((0,y0,w,y0+nh)).resize((W,H),Image.LANCZOS)
g=Image.new('L',(W,H),0); gd=ImageDraw.Draw(g)
for y in range(H):
    a=max(0,(y-1600)/560); gd.line([(0,y),(W,y)],fill=int(215*min(1,a)))
im=Image.composite(Image.new('RGB',(W,H),(17,18,15)),im,g)
d=ImageDraw.Draw(im)
WH=(255,255,250); G=(93,195,155); M=(165,168,160)
X=150; BASE=2010
s=4.2; oy=BASE-78
def L(p,q,c): d.line([(X+p[0]*s,oy+p[1]*s),(X+q[0]*s,oy+q[1]*s)],fill=c,width=15)
L((4.4,16.6),(8.2,3.4),WH); L((14.2,16.6),(18,3.4),G)
f=ImageFont.truetype('/System/Library/Fonts/Avenir Next.ttc',76,index=8)
x=X+112; y=oy-4
for t,c in (('HYPR',WH),('/',G),('D',WH)):
    d.text((x,y),t,font=f,fill=c); x+=d.textlength(t,font=f)
m=ImageFont.truetype('/System/Library/Fonts/SFNSMono.ttf',34)
rows=[('SYSTEM','AMD BC-250  ·  Zen 2 + RDNA 2  ·  16 GB GDDR6'),
      ('FIRMWARE','P3.00  ·  DXEv3  ·  SMU unlocked  ·  AMD CBS menus'),
      ('BUILD','hyprd.co')]
lw=max(d.textlength(a,font=m) for a,_ in rows)+40
vw=max(d.textlength(b,font=m) for _,b in rows)
rx=W-150-lw-vw; ry=BASE-3*58+14
for i,(a,b) in enumerate(rows):
    d.text((rx,ry+i*58),a,font=m,fill=M)
    d.text((rx+lw,ry+i*58),b,font=m,fill=(G if a=='BUILD' else WH))
d.line([(rx,ry-28),(W-150,ry-28)],fill=(70,72,66),width=2)
im.save(sys.argv[1],quality=int(sys.argv[2]),optimize=False,progressive=False,subsampling=2)
