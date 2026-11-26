import re
from decimal import Decimal
from PIL import Image, ImageOps
import numpy as np

def bands(im):
 a=np.asarray(im.convert('RGB')); h,w=a.shape[:2]; v=np.median(a[:,int(w*.40):int(w*.62),0],axis=1); y=np.arange(h)
 idx=np.flatnonzero((v>=22)&(v<=38)&(y>=int(w*.375))&(y<int(h*.902)))
 groups=np.split(idx,np.where(np.diff(idx)>max(3,int(w*.009)))[0]+1)
 return [(int(g[0]),int(g[-1])+1) for g in groups if len(g)>w*.15]

def parse_mobile(im,base,ocr,parse_date):
 im=im.convert('RGB'); w=im.width
 if im.height/w<1.6: raise ValueError('Ожидается вертикальный скриншот рассчитанных купонов.')
 if w<650: raise ValueError(f'Слишком маленькое изображение ({w} × {im.height}). Загрузите исходный скриншот из Фото или ZIP без сжатия, чтобы избежать ошибочных сумм.')
 im=im.resize((1170,round(im.height*1170/w)),Image.Resampling.LANCZOS); w=1170
 a=np.asarray(im); v=np.median(a[:,468:725,0],axis=1); results=[]; skipped=found=0; diagnostics=[]
 def read(box, threshold=65, psm=7, numeric=False):
  arr=np.asarray(im.crop(tuple(map(int,box)))); gray=Image.fromarray(255-np.max(arr,axis=2).astype('uint8'))
  gray=gray.point(lambda x:0 if x<255-threshold else 255); gray=ImageOps.expand(gray,border=12,fill=255)
  return ' '.join(ocr(gray,psm,numeric=numeric)).strip()
 def currency(s):
  s=re.sub(r'\s+',' ',s.strip()); m=re.fullmatch(r'(\d+(?: \d{3})*(?:[.,]\d{1,2})?)\s*[₽РрPpRr]',s)
  if not m: raise ValueError('сумма: '+s)
  n=Decimal(m[1].replace(' ','').replace(',','.'))
  if n<=0: raise ValueError('сумма')
  return int(n*100)
 def get_amount(box):
  votes=[]
  for threshold in (65,115,85,145):
   try: votes.append(currency(read(box,threshold)))
   except (ValueError,ArithmeticError): pass
  if len(votes)>=2 and len(set(votes))==1: return votes[0]
  # If OCR confuses the currency glyph, crop it geometrically and read digits only.
  arr=np.asarray(im.crop(tuple(map(int,box)))); mask=arr.max(axis=2)>90; xs=np.flatnonzero(mask.sum(axis=0)>=2)
  if len(xs):
   gs=np.split(xs,np.where(np.diff(xs)>max(3,int(w*.003))) [0]+1)
   if len(gs)>=2 and gs[-1][0]-gs[-2][-1]>=5:
    glyph=mask[:,gs[-1][0]:gs[-1][-1]+1]; glyph=glyph[glyph.any(axis=1)]
    if glyph.shape[0]>=15 and .45<glyph.shape[1]/glyph.shape[0]<1.2:
     # The ruble glyph must have its distinctive second horizontal bar.
     bars=glyph.sum(axis=1)/glyph.shape[1]; mid=bars[int(len(bars)*.38):int(len(bars)*.82)]
     if len(mid) and max(mid)>.60:
      numeric_box=(box[0],box[1],box[0]+int(gs[-1][0])-2,box[3]); nv=[]
      for thr in (65,115):
       t=read(numeric_box,thr,numeric=True)
       if re.fullmatch(r"\d+(?:[.,]\d{1,2})?",t):
        val=Decimal(t.replace(",",".")); nv.append(int(val*100))
      if len(nv)==2 and nv[0]==nv[1] and nv[0]>0 and all(x==nv[0] for x in votes):return nv[0]
  raise ValueError('неоднозначная сумма '+str(votes))
 for top,bottom in bands(im):
  if bottom-top<290: skipped+=1; continue
  header=read((75,top+18,670,min(top+160,bottom)),65,6)
  status=re.search(r'(Выигрыш|Проигрыш|Возврат)\s+(Ординар|Экспресс)',header,re.I)
  if not status:
   skipped+=1; diagnostics.append((top,bottom,'header',header)); continue
  found+=1
  try:
   dt=parse_date(header[status.end():].replace(' в ',' ').strip(),base)
   cand=np.flatnonzero((v[bottom-145:bottom]>=30)&(v[bottom-145:bottom]<=38))+bottom-145
   groups=np.split(cand,np.where(np.diff(cand)>5)[0]+1)
   valid=[g for g in groups if len(g)>=48 and g[-1]>=bottom-12]
   if not valid: raise ValueError('нет нижней строки')
   foot=int(valid[-1][0]);
   if foot<top+230 or foot>bottom-48: raise ValueError('обрезана нижняя строка')
   odds_votes=[]
   for thr in (90,145,115,175):
    raw=read((955,foot,1110,bottom),thr)
    if re.fullmatch(r'\d+(?:[.,]\d{1,3})?',raw):
     val=Decimal(raw.replace(',','.'))
     if val>=1: odds_votes.append(val)
   if len(odds_votes)<2 or len(set(odds_votes))!=1: raise ValueError('неоднозначный коэффициент '+str(odds_votes))
   odds=odds_votes[0]
   outcome=status[1].lower(); kind=status[2].lower()
   if outcome=='проигрыш': stake=get_amount((75,foot,500,bottom)); payout=0
   else:
    region=a[foot:bottom,75:850]; r,g,b=region[:,:,0].astype(int),region[:,:,1].astype(int),region[:,:,2].astype(int)
    xs=np.flatnonzero(((g>r+25)&(g>b+10)&(g>75)).sum(axis=0)>=3)
    if not len(xs): raise ValueError('нет выплаты')
    split=75+int(xs[0]); stake=get_amount((75,foot,split-5,bottom))
    gs=np.split(xs,np.where(np.diff(xs)>max(5,int(w*.009)))[0]+1)
    if len(gs)<2: raise ValueError('нет суммы выплаты')
    payout=get_amount((75+int(gs[1][0])-3,foot,850,bottom))
    if outcome=='возврат' and payout!=stake: raise ValueError('возврат не совпадает')
    if outcome=='выигрыш' and (payout<stake or abs(Decimal(stake)*odds-payout)>max(100,Decimal(stake)*Decimal('0.005'))): raise ValueError('сумма выплаты не согласуется с коэффициентом')
   results.append((dt,kind,outcome,stake,payout,format(odds.normalize(),'f')))
  except (ValueError,ArithmeticError) as e:
   skipped+=1; diagnostics.append((top,bottom,str(e),header))
 return results,skipped,found,diagnostics
