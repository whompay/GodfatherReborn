"""Draw Xbox controller prompts on the locally generated IFKBMIC4 atlas."""
from pathlib import Path
import struct
import tempfile
import numpy as np
from PIL import Image, ImageFont, ImageDraw
import gf_glyphs as G

ss=5
ink='#101217'; rim='#d7dde1'; paper='#f6f4ec'; gold='#ffcb50'
def glyph(w,h,name,font):
 W,H=w*ss,h*ss
 im=Image.new('RGBA',(W,H))
 d=ImageDraw.Draw(im)
 def text(s,frac=.6,color=paper,outline=0,x=.5,y=.5):
  for sz in range(H,4,-2):
   ft=ImageFont.truetype(font,sz)
   l,t,r,b=ft.getbbox(s)
   if r-l<=W*.83 and b-t<=H*frac:break
  d.text((int(W*x-(l+r)/2),int(H*y-(b+t)/2)),s,fill=color,font=ft,stroke_width=outline,stroke_fill='#050609')
 def roundbutton(s,c=paper,frac=.46,dx=0,dy=0):
  diam=min(W,H)-ss*2
  x,y=(W-diam)//2,(H-diam)//2
  d.ellipse((x,y,x+diam,y+diam),ink,outline='#060607',width=ss*2)
  d.ellipse((x+8,y+8,x+diam-8,y+diam-8),'#20242b',outline=c,width=6)
  text(s,frac,c,0,.5+dx,.5+dy)
 if name in ('A','B','X','Y'):
  c={'A':'#87f576','B':'#ff665a','X':'#61c6ff','Y':'#ffda43'}[name]
  roundbutton(name,c,.53)
 elif name in ('RB','LB','RT','LT'):
  a=3 if name.endswith('T') else 1
  d.rounded_rectangle((ss,a*ss,W-ss,H-a*ss),8*ss,ink,outline='#050509',width=5)
  d.rounded_rectangle((ss+8,a*ss+8,W-ss-8,H-a*ss-8),6*ss,'#252a30',outline=rim,width=6)
  text(name,.49 if a==1 else .42)
 elif name in ('MENU','VIEW'):text(name,.75,paper,ss*2)
 elif name in ('menu','view'):
  d.rounded_rectangle((ss*2,2,W-ss*2,H-2),H//2,ink,outline=rim,width=6)
  u,v=W//2,H//2
  if name=='menu':
   for i in (-1,0,1): d.line((u-51,v+i*22,u+51,v+i*22),paper,10)
  else:
   for i in [-1,1]:
    d.rectangle((u-29+i*16,v-20+i*10,u+29+i*16,v+20+i*10),ink,outline=paper,width=8)
 elif name.startswith('DP'):
  for x,y in ((.5,.2),(.5,.8),(.2,.5),(.8,.5),(.5,.5)):
   d.rounded_rectangle((int((x-.157)*W),int((y-.157)*H),int((x+.157)*W),int((y+.157)*H)),6,ink,outline=rim,width=5)
 elif name.startswith('sx'):
  text(name[2:],.58,gold,ss*2)
 else:
  parts=name.split('_')
  if len(parts)>1 and parts[1] in ('U','L','D','R'):
   dx,dy={'U':(0,-1),'D':(0,1),'L':(-1,0),'R':(1,0)}[parts[1]]
   roundbutton(parts[0],rim,.288,-dx*.056,-dy*.056)
   c=W*.5+dx*W*.352; v=H*.5+dy*H*.352
   d.polygon([(c+dx*17,v+dy*17),(c-dx*12+dy*24,v-dy*12+dx*24),(c-dx*12-dy*24,v-dy*12-dx*24)],fill=gold)
  else:roundbutton(parts[0],gold if 'CLICK' in name else paper,.40)
 return np.array(im.resize((w,h),Image.Resampling.LANCZOS))

def build_xbox(path, font):
    path = Path(path)
    data = path.read_bytes()
    w, h, fmt, size, checksum = struct.unpack('<5I', data[12:32])
    if data[:8] != b'IFKBMIC4' or (w,h,fmt,size) != (512,256,0x87,131072) or len(data)!=32+4*size:
        raise ValueError("Unexpected controller atlas")
    pos=32+2*size
    base=data[pos:pos+size]
    with tempfile.TemporaryDirectory() as tmp:
        t=Path(tmp)/'input.tex'
        t.write_bytes(b'GFTEX1\0\0'+data[12:32]+base)
        pad=G.decode(str(t))[4].astype(np.uint8)
    def make(w,h,label):
        return glyph(w,h,label,font)
    out=pad.copy()
    remap=dict(CROSS='A',CIRCLE='B',SQUARE='X',TRIANGLE='Y',SELECT_TXT='VIEW',SELECT_BTN='view',START_TXT='MENU',START_BTN='menu',R1='RB',L1='LB',R2='RT',L2='LT',L3='LS_CLICK',R3_A='RS_CLICK',R3_B='RS_CLICK')
    for key,rect in G.CELLS.items():
     x,y,X,Y=rect
     out[y:Y,x:X]=make(X-x,Y-y,remap.get(key,key))
    # The gold directional arrows outside the action cells belong to the game's HUD.
    for x,y,X,Y,label in [(28,140,58,169,'RS_CLICK'),(278,29,308,58,'sxRS+'),(347,56,387,93,'RS_CLICK'),(446,10,476,43,'DP'),(434,66,464,97,'DP'),(443,115,467,140,'DP'),(342,186,374,218,'DP'),(438,186,470,218,'DP')]:
     out[y:Y,x:X]=make(X-x,Y-y,label)
    # Replace the circular motion symbol itself with the new command.
    out[29:81,266:320]=0
    out[30:53,266:320]=make(54,23,'sxRS +')
    out[53:81,266:320]=make(54,28,'sxUP')
    new=G.enc_dxt3(out,pad,base)
    assert len(new)==size
    for key,label in dict(L1='LT',R1='RT',L2='LB',R2='RB').items():
     x,y,X,Y=G.CELLS[key]
     out[y:Y,x:X]=make(X-x,Y-y,label)
    armed=G.enc_dxt3(out,pad,base)
    path.write_bytes(data[:pos]+new+data[pos+size:]+b'GFXBOX01'+armed)
