import io, re, sqlite3, os, shutil, zipfile, subprocess, tempfile, csv
from pathlib import Path
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from PIL import Image, ImageOps
import numpy as np
from flask import Flask, request, render_template_string, redirect, Response, url_for, jsonify
from threading import Thread, Lock
from uuid import uuid4
from mobile import parse_mobile
from storage import connect
app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=150*1024*1024
ROOT=Path(__file__).resolve().parent
DB=ROOT/'statsbet-v03.db'
MONTHS='января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
def db():
 return connect(DB)

def rows(im):
 w,h=im.size; left=int(w*.22); right=int(w*.36)
 a=np.asarray(im.crop((max(0,left-1),0,min(w,right+1),h)).convert('RGB'))
 offset=max(0,left-1); r,g,b=(a[:,:,i].astype(np.int16) for i in range(3))
 mask=((r>g+25)&(r>b+15)&(r<200))|((g>r+25)&(g>b+5)&(g<180))
 scores=mask[:,left-offset:right-offset].sum(axis=0); x=left+int(scores.argmax()); j=x-offset
 ys=np.flatnonzero(mask[:,max(0,j-1):j+2].any(axis=1)); groups=np.split(ys,np.where(np.diff(ys)>2)[0]+1)
 return [(x,int((p[0]+p[-1])/2), 1 if g[int((p[0]+p[-1])/2),j]>r[int((p[0]+p[-1])/2),j] else -1) for p in groups if len(p)>=max(8,int(w*.014))]

def engine():
 for p in [shutil.which('tesseract'),r'C:\Program Files\Tesseract-OCR\tesseract.exe',r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe']:
  if p and Path(p).exists(): return p
 raise RuntimeError('Установите Tesseract OCR с русским языком (rus).')
def ocr(im, psm=6, numeric=False, tsv=False):
 with tempfile.TemporaryDirectory() as d:
  p=Path(d)/'input.png'; im.save(p)
  args=[engine(),str(p),'stdout','-l','eng' if numeric else 'rus+eng','--psm',str(psm)]
  if numeric: args+=['-c','tessedit_char_whitelist=0123456789+-,.']
  if tsv: args+=['tsv']
  run=subprocess.run(args,capture_output=True,encoding='utf-8',errors='replace',env={**os.environ,'OMP_THREAD_LIMIT':'1'})
  if run.returncode: raise RuntimeError(run.stderr)
  return run.stdout.splitlines()
def parse_date(s,base):
 t=re.search(r'(\d{1,2})[:.](\d{2})\s*$',s.strip());
 if not t: raise ValueError('time')
 s=s[:t.start()].lower(); d=base
 if 'сегодня' in s: pass
 elif 'вчера' in s: d-=timedelta(days=1)
 else:
  m=re.search(r'(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?',s)
  if not m or m[2] not in MONTHS: raise ValueError('date')
  d=date(int(m[3] or base.year),MONTHS.index(m[2])+1,int(m[1]));
  if not m[3] and d>base: d=d.replace(year=d.year-1)
 return datetime.combine(d,datetime.min.time()).replace(hour=int(t[1]),minute=int(t[2])).isoformat(timespec='minutes')
def parse_line(s,sign,base):
 s=s.strip()
 k=re.match(r'(Прогноз|Транзакция)\s+',s,re.I)
 if not k: raise ValueError('type')
 m=re.search(r'([+\-−])\s*(\d[\d ,.]*?)\s*(?:[₽РрPpRr]|руб\.?)?\s*$',s)
 if not m: raise ValueError('amount')
 val=Decimal(m[2].strip().replace(' ','').replace(',','.')); actual=1 if m[1]=='+' else -1
 if actual!=sign or val<=0 or val*100!=int(val*100): raise ValueError('amount')
 return (parse_date(s[k.end():m.start()],base),k[1].lower(),actual*int(val*100))

# Pixel templates of the ruble glyph in the supplied BetBoom layout. These
# are used only to delimit the numeric field, not to classify free bets.
RUBLE_GLYPHS = [
 ('.######.','.##...##','.##...##','.##...##','#######.','.##.....','#######.','.##.....','.##.....','.##.....'),
 ('#######.','###..###','###...##','###..###','#######.','###.....','#######.','###.....','###.....','###.....'),
 ('.#######.','.###..###','.###..###','.###..###','########.','.###.....','########.','.###.....','.###.....','.###.....'),
 ('.#######.','.##...##.','.##...###','.##...##.','#######..','.##......','#######..','.##......','.##......','.##......'),
]

def numeric_crop(im,card):
 x,y,sign=card; w=im.width; scale=w/1280
 # Only the value baseline, not the gray label above it.
 crop=im.crop((round(w-116*scale),round(y+scale),round(w-8*scale),round(y+20*scale))).convert('RGB')
 a=np.asarray(crop); mask=a.max(axis=2)>135
 xs=np.flatnonzero(mask.any(axis=0))
 if not len(xs): return None
 groups=np.split(xs,np.where(np.diff(xs)>1)[0]+1)
 if len(groups)<2: return None
 last=groups[-1]; g=mask[:,last[0]:last[-1]+1]; g=g[g.any(axis=1)]
 # Compare normalized glyph shapes, allowing browser zoom/antialiasing.
 def norm(m):
  return np.asarray(Image.fromarray(m.astype(np.uint8)*255).resize((18,20),Image.Resampling.NEAREST))>127
 glyph=norm(g)
 dist=min(np.mean(glyph!=norm(np.array([[c=='#' for c in r] for r in pattern]))) for pattern in RUBLE_GLYPHS)
 if dist>0.17 or last[0]-groups[-2][-1]<max(2,round(3*scale)): return None
 return crop.crop((0,0,int(last[0])-1,crop.height)).convert('L')

def amount_value(s,sign):
 s=s.strip().replace('−','-')
 # Never infer sign, never concatenate groups of OCR words.
 if not re.fullmatch(r'[+-]\s*(?:[0-9]{1,3}(?: [0-9]{3})+|[0-9]+)(?:[.,][0-9]{1,2})?',s): raise ValueError('amount syntax')
 if (1 if s[0]=='+' else -1)!=sign: raise ValueError('amount sign')
 v=Decimal(s[1:].replace(' ','').replace(',','.'))
 if v<=0: raise ValueError('amount zero')
 return sign*int(v*100)

def ocr_rows(sheet,lineh,count,numeric=False):
 # TSV coordinates bind OCR words to the source row. Missing lines cannot
 # shift all subsequent operations into the wrong dates.
 result=[[] for _ in range(count)]
 for r in csv.DictReader(ocr(sheet,6,numeric=numeric,tsv=True),delimiter='\t'):
  if r.get('level')!='5' or not r.get('text','').strip(): continue
  idx=(int(r['top'])+int(r['height'])//2)//lineh
  if 0<=idx<count: result[idx].append((int(r['left']),r['text'].strip()))
 return [' '.join(t for _,t in sorted(words)) for words in result]

def parse(im,base):
 im=im.convert('RGB'); w,h=im.size; found=rows(im); result=[]; skipped=0; scale=w/1280; lineh=100
 def prep(crop,threshold,zoom):
  crop=ImageOps.invert(crop.convert('L'))
  if threshold is not None: crop=crop.point(lambda v: 255 if v>threshold else 0)
  return crop.resize((max(1,round(crop.width*zoom/scale)),max(1,round(crop.height*zoom/scale))),Image.Resampling.LANCZOS)
 def text_line(card,threshold):
  x,y,sign=card; sheet=Image.new('L',(1100,lineh),255)
  for left,right,dy1,dy2,dest in [(x+65*scale,x+245*scale,-13,15,12),(w-315*scale,w-125*scale,-3,19,450)]:
   crop=im.crop((round(left),round(y+dy1*scale),round(right),round(y+dy2*scale)))
   sheet.paste(prep(crop,threshold,2.4),(dest,15))
  return sheet
 def amount_line(crop,threshold,zoom):
  sheet=Image.new('L',(520,lineh),255)
  if crop is not None: sheet.paste(prep(crop,threshold,zoom),(20,15))
  return sheet
 def identity(s):
  k=re.match(r'(Прогноз|Транзакция)\s+',s.strip(),re.I)
  if not k: raise ValueError('type')
  return parse_date(s.strip()[k.end():],base),k[1].lower()
 for start in range(0,len(found),30):
  batch=found[start:start+30]; crops=[numeric_crop(im,c) for c in batch]
  def batch_read(make,width,numeric=False):
   sheet=Image.new('L',(width,lineh*len(batch)),255)
   for i in range(len(batch)): sheet.paste(make(i),(0,i*lineh))
   return ocr_rows(sheet,lineh,len(batch),numeric)
  texts=batch_read(lambda i:text_line(batch[i],170),1100)
  amounts1=batch_read(lambda i:amount_line(crops[i],170,3),520,True)
  amounts2=batch_read(lambda i:amount_line(crops[i],None,3.8),520,True)
  for i,card in enumerate(batch):
   try: ident=identity(texts[i])
   except (ValueError,ArithmeticError):
    ident=None
    for threshold in (150,None,200):
     try: ident=identity(' '.join(ocr(text_line(card,threshold),7))); break
     except (ValueError,ArithmeticError): pass
   votes=[]
   for t in (amounts1[i],amounts2[i]):
    try: votes.append(amount_value(t,card[2]))
    except (ValueError,ArithmeticError): pass
   cents=None
   if crops[i] is not None:
    if len(votes)==2 and votes[0]==votes[1]: cents=votes[0]
    else:
     for threshold,zoom in [(140,3.5),(190,4)]:
      try: votes.append(amount_value(' '.join(ocr(amount_line(crops[i],threshold,zoom),7,numeric=True)),card[2]))
      except (ValueError,ArithmeticError): pass
     # Accept only when two readings agree and no other valid reading contradicts them.
     if len(votes)>=2 and len(set(votes))==1: cents=votes[0]
   if ident is None or cents is None: skipped+=1
   else: result.append((*ident,cents))
 return result,skipped,len(found)

def base_date(name,fallback):
 m=re.search(r'(20\d\d-\d\d-\d\d)',name); return date.fromisoformat(m[1] if m else fallback)
@app.post('/import')
def upload():
 added=dups=skipped=found=rejected=0; errors=[]
 for f in request.files.getlist('files'):
  try:
   data=f.read(); entries=[(f.filename,data)]
   if zipfile.is_zipfile(io.BytesIO(data)):
    with zipfile.ZipFile(io.BytesIO(data)) as z: entries=[(n,z.read(n)) for n in z.namelist() if n.lower().endswith(('.png','.jpg','.jpeg')) and z.getinfo(n).file_size<100_000_000]
   for name,raw in entries:
    im=Image.open(io.BytesIO(raw)); result,s,n=parse(im,base_date(name,request.form['capture'])); skipped+=s; found+=n
    with db() as c:
     for row in result:
      cur=c.execute('INSERT INTO ops VALUES (?,?,?) ON CONFLICT DO NOTHING',row); added+=cur.rowcount; dups+=1-cur.rowcount
  except Exception as e: errors.append(str(e))
 return redirect(url_for('dashboard', msg=f'Найдено карточек: {found}. Добавлено: {added}. Дубликаты: {dups}. Не распознано: {skipped}. '+ ('Итоги предварительные: часть операций не учтена. ' if skipped or errors else '') + ' '.join(errors)), code=303)
MONTH_NAMES='Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь'.split()
def period():
 month=request.args.get('month',''); a=request.args.get('from',''); b=request.args.get('to',''); error=''
 try:
  if month:
   if not re.fullmatch(r'\d{4}-\d{2}',month): raise ValueError()
   start=date.fromisoformat(month+'-01'); end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
   a,b=start.isoformat(),end.isoformat()
  else:
   for v in (a,b):
    if v and date.fromisoformat(v).isoformat()!=v: raise ValueError()
  if a and b and a>b: error='Дата начала позже даты окончания.'
 except (ValueError,OverflowError): error='Некорректный период.'
 return a,b,month,error

def filtered():
 a,b,month,error=period()
 if error: return []
 with db() as c: return c.execute("SELECT * FROM ops WHERE (?='' OR dt>=?) AND (?='' OR dt<=?) ORDER BY dt DESC",(a,a,b,b+'T23:59')).fetchall()

def available_months():
 with db() as c: values=c.execute('SELECT DISTINCT substr(dt,1,7) FROM ops ORDER BY 1 DESC').fetchall()
 return [(v, f'{MONTH_NAMES[int(v[5:7])-1]} {v[:4]}') for v, in values]

@app.post('/clear')
def clear():
 with db() as c: c.execute('DELETE FROM ops')
 return redirect('/')
@app.get('/export')
def export():
 s=io.StringIO(); wr=csv.writer(s,delimiter=';'); wr.writerow(['Дата','Тип','Сумма, руб.']); wr.writerows((d,k,str(Decimal(v)/100).replace('.',',')) for d,k,v in filtered()); return Response('\ufeff'+s.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=statsbet.csv'})
@app.get('/')
def dashboard():
 a,b,month,error=period(); data=filtered(); p=[v for d,k,v in data if k=='прогноз']; t=[v for d,k,v in data if k=='транзакция']; spent=-sum(v for v in p if v<0); paid=sum(v for v in p if v>0); dep=sum(v for v in t if v>0); out=-sum(v for v in t if v<0)
 debit_count=sum(v<0 for v in p); payout_count=sum(v>0 for v in p)
 money=lambda x:f'{x/100:,.2f} ₽'.replace(',',' ')
 sign_class=lambda x:'pos' if x>0 else 'neg' if x<0 else ''
 signed=lambda x:('+' if x>0 else '')+money(x)
 net=paid-spent; cash=out-dep
 groups=[('Прогнозы',[
 ('Чистый результат',signed(net),sign_class(net),''),
 ('Списания',money(spent),'neg',''),('Выплаты',money(paid),'pos',''),
 ('ROI по потокам',f'{net/spent*100:+.2f}%' if spent and net else '0.00%' if spent else '—',sign_class(net) if spent else '', ''),
 ('Списаний',debit_count,'',''),('Выплат',payout_count,'',''),
 ('Среднее списание',money(spent/debit_count) if debit_count else '—','',''),
 ('Выплат / списаний',f'{payout_count/debit_count*100:.2f}%' if debit_count else '—','','Не проходимость: число выплат на 100 списаний; возможны возвраты и выплаты по ставкам другого периода.')]),
 ('Транзакции',[('Пополнения',money(dep),'pos',''),('Выводы',money(out),'',''),('Разница выводов и пополнений',signed(cash),sign_class(cash),''),('Количество пополнений',sum(v>0 for v in t),'',''),('Количество выводов',sum(v<0 for v in t),'','')])]
 params={'month':month} if month else {'from':a,'to':b}
 return render_template_string(HTML,data=data,msg=request.args.get('msg',''),today=date.today().isoformat(),money=money,groups=groups,months=available_months(),month=month,start=a,end=b,error=error,export_url=url_for('export',**params))
HTML='''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>StatsBet</title><style>*{box-sizing:border-box}body{background:#10141d;color:#e8edf7;font:15px system-ui;margin:0}main{max-width:1100px;margin:auto;padding:32px}h1{font-size:36px;margin:0;color:#83e5bd}h2{margin-top:32px}.muted{color:#9ba9bd}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}.tile,form,.notice{background:#1b2330;border:1px solid #303d50;border-radius:14px;padding:18px}.value{font-size:25px;font-weight:700;margin-top:8px}input,button,a.btn{background:#273548;color:white;border:1px solid #43536b;border-radius:8px;padding:10px;margin:5px;text-decoration:none}button{background:#83e5bd;color:#10271e;font-weight:bold;cursor:pointer}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:12px;border-bottom:1px solid #303d50}.pos{color:#83e5bd}.neg{color:#ff9292}.hint{font-size:12px;line-height:1.45;margin-top:8px}.tile:has(.value.pos){border-color:#315c50}.tile:has(.value.neg){border-color:#69434b}.periods{display:grid;gap:12px}.periods form{margin:0}select{background:#273548;color:white;border:1px solid #43536b;border-radius:8px;padding:10px;margin:5px;font:inherit}.actions{display:flex;flex-wrap:wrap;gap:5px}.label{display:block;color:#9ba9bd;margin-bottom:6px}.active{outline:2px solid #83e5bd}nav{margin:18px 0}.scroll{overflow-x:auto} @media(max-width:600px){main{padding:16px}h1{font-size:30px}.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.tile,form,.notice{padding:12px}.value{font-size:20px;overflow-wrap:anywhere}input,select{max-width:100%;min-width:0}td,th{padding:8px}table{font-size:13px}body{overflow-wrap:anywhere}} </style><main><h1>StatsBet</h1><p class="muted">Локальный финансовый журнал · версия 0.6.1</p><nav class="actions"><a class="btn active" href="/">Баланс · ПК</a><a class="btn" href="/coupons">Купоны · Телефон</a></nav><form onsubmit="document.getElementById('busy').hidden=false; this.querySelector('button').disabled=true" action="/import" method="post" enctype="multipart/form-data"><b>Импорт истории баланса</b><p class="muted">PNG, JPG или ZIP. Для файлов без даты в имени укажите дату снимка. Загружайте только историю рублёвых операций. Неоднозначные суммы исключаются из расчётов.</p><input type="file" name="files" multiple required accept=".png,.jpg,.jpeg,.zip"><input type="date" name="capture" value="{{today}}" required><button>Импортировать</button><p id="busy" hidden>Распознавание выполняется… <progress></progress></p></form>{% if msg %}<p class="notice">{{msg}}</p>{% endif %}<form action="/clear" method="post" onsubmit="return confirm('Удалить историю баланса?')"><button>Очистить базу</button></form><h2>Период</h2><div class="periods"><form action="/" method="get"><label class="label" for="month">Выбрать месяц</label><select id="month" name="month" onchange="this.form.submit()"><option value="">Все месяцы</option>{% for key,label in months %}<option value="{{key}}" {% if key==month %}selected{% endif %}>{{label}}</option>{% endfor %}</select><noscript><button>Показать</button></noscript></form><form action="/" method="get"><label class="label">Произвольный период</label><input type="date" aria-label="Дата начала" name="from" value="{{start}}"><input type="date" aria-label="Дата окончания" name="to" value="{{end}}"><button type="submit">Применить</button><a class="btn" href="/">Сбросить</a>{% if not error %}<a class="btn" href="{{export_url}}">CSV для Excel</a>{% endif %}</form></div>{% if error %}<p class="notice neg">{{error}}</p>{% else %}<p class="muted">{% if start or end %}Период: {{start or 'начало истории'}} — {{end or 'конец истории'}}{% else %}Вся история{% endif %} · {{data|length}} операций</p>{% endif %}{% for title,items in groups %}<h2>{{title}}</h2><div class="grid">{% for label,value,tone,note in items %}<div class="tile"><div class="muted">{{label}}</div><div class="value {{tone}}">{{value}}</div>{% if note %}<div class="muted hint">{{note}}</div>{% endif %}</div>{% endfor %}</div>{% endfor %}<h2>История · {{data|length}}</h2><div class="scroll"><table><tr><th>Дата и время</th><th>Тип</th><th>Сумма</th></tr>{% for d,k,v in data %}<tr><td>{{d.replace('T',' ')}}</td><td>{{k|capitalize}}</td><td class="{{'pos' if v>0 else 'neg'}}">{{money(v)}}</td></tr>{% endfor %}</table></div><h2>Резервная копия</h2><p class="muted">Переносит баланс и купоны вместе. Существующие записи не удаляются.</p><p><a class="btn" href="/backup">Скачать резервную копию JSON</a></p><form action="/restore" method="post" enctype="multipart/form-data" onsubmit="return confirm('Добавить записи из резервной копии?')"><input type="file" name="backup" accept=".json" required><button>Восстановить копию</button></form></main></html>'''
def mobile_capture_date(name,im,fallback):
 # Filename date takes precedence, then original photo metadata, then user input.
 m=re.search(r'(20\d\d-\d\d-\d\d)',name)
 if m:return date.fromisoformat(m[1])
 try:
  exif=im.getexif()
  stamp=exif.get_ifd(34665).get(36867) or exif.get(306)
  if stamp:return datetime.strptime(str(stamp)[:10],'%Y:%m:%d').date()
 except (ValueError,TypeError,AttributeError,KeyError,OSError):pass
 return date.fromisoformat(fallback)

@app.post('/coupons/import')
def upload_coupons():
 added=dups=skipped=found=rejected=0; errors=[]
 for f in request.files.getlist('files'):
  try:
   data=f.read(); entries=[(f.filename,data)]
   if zipfile.is_zipfile(io.BytesIO(data)):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
     entries=[(n,z.read(n)) for n in z.namelist() if n.lower().endswith(('.png','.jpg','.jpeg')) and z.getinfo(n).file_size<100_000_000]
   for name,raw in entries:
    try:
     im=Image.open(io.BytesIO(raw)); result,s,n,diag=parse_mobile(im,mobile_capture_date(name,im,request.form['capture']),ocr,parse_date); skipped+=s; found+=n
     if not n: errors.append(f'{name}: полных заголовков купонов не обнаружено.')
     with db() as c:
      for row in result:
       cur=c.execute('INSERT INTO coupons VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING',row); added+=cur.rowcount; dups+=1-cur.rowcount
    except Exception as e: rejected+=1; errors.append(f'{name}: {e}')
  except Exception as e: rejected+=1; errors.append(str(e))
 return redirect(url_for('coupons',msg=f'Добавлено: {added}. Дубликаты: {dups}. Неполные или нераспознанные карточки: {skipped}. Отклонено файлов: {rejected}. '+ ' '.join(errors)),code=303)

# One bounded OCR job per server process. The browser uploads images one at a time.
_coupon_job_lock=Lock()
_coupon_job=None

def _process_coupon_job(job_id, name, raw, capture):
 global _coupon_job
 try:
  with Image.open(io.BytesIO(raw)) as im:
   if im.width*im.height>12_000_000: raise ValueError('Изображение слишком большое для мобильного импорта.')
   result,skipped,found,diag=parse_mobile(im,mobile_capture_date(name,im,capture),ocr,parse_date)
  added=dups=0
  with db() as c:
   for row in result:
    cur=c.execute('INSERT INTO coupons VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING',row)
    added+=cur.rowcount; dups+=1-cur.rowcount
  outcome={'state':'done','added':added,'dups':dups,'skipped':skipped,'rejected':0,'message': '' if found else 'Полных заголовков купонов не обнаружено.'}
 except Exception:
  app.logger.exception('Coupon OCR job failed')
  outcome={'state':'error','added':0,'dups':0,'skipped':0,'rejected':1,'message':'Не удалось обработать файл. Проверьте формат и качество снимка или логи Render.'}
 with _coupon_job_lock:
  if _coupon_job and _coupon_job['id']==job_id: _coupon_job.update(outcome)

@app.post('/coupons/jobs')
def create_coupon_job():
 global _coupon_job
 f=request.files.get('files'); capture=request.form.get('capture','')
 try: date.fromisoformat(capture)
 except ValueError: return jsonify(message='Укажите дату снимка.'),400
 if not f or not f.filename.lower().endswith(('.png','.jpg','.jpeg')): return jsonify(message='Выберите PNG или JPEG.'),400
 raw=f.read(12*1024*1024+1)
 if not raw or len(raw)>12*1024*1024: return jsonify(message='Размер файла должен быть не более 12 МБ.'),400
 with _coupon_job_lock:
  if _coupon_job and _coupon_job['state']=='running': return jsonify(message='Другой снимок ещё обрабатывается. Повторите позже.'),409
  job_id=uuid4().hex; _coupon_job={'id':job_id,'state':'running'}
  Thread(target=_process_coupon_job,args=(job_id,f.filename,raw,capture),daemon=True).start()
 return jsonify(id=job_id,state='running'),202

@app.get('/coupons/jobs/<job_id>')
def coupon_job_status(job_id):
 with _coupon_job_lock:
  if not _coupon_job or _coupon_job['id']!=job_id: return jsonify(message='Задание недоступно. Сервер мог перезапуститься. Повторите импорт; дубликаты будут исключены.'),404
  return jsonify(dict(_coupon_job))

def coupon_data():
 a,b,month,error=period()
 if error:return []
 with db() as c:return c.execute("SELECT * FROM coupons WHERE (?='' OR dt>=?) AND (?='' OR dt<=?) ORDER BY dt DESC",(a,a,b,b+'T23:59')).fetchall()

@app.get('/coupons/export')
def coupon_export():
 s=io.StringIO(); wr=csv.writer(s,delimiter=';'); wr.writerow(['Дата','Тип','Результат','Ставка, руб.','Выплата, руб.','Коэффициент','Прибыль, руб.'])
 for d,k,o,st,pa,od in coupon_data():wr.writerow([d,k,o,str(Decimal(st)/100).replace('.',','),str(Decimal(pa)/100).replace('.',','),od.replace('.',','),str(Decimal(pa-st)/100).replace('.',',')])
 return Response('\ufeff'+s.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=statsbet-coupons.csv'})

@app.post('/coupons/clear')
def clear_coupons():
 with db() as c:c.execute('DELETE FROM coupons')
 return redirect('/coupons',code=303)

@app.get('/coupons')
def coupons():
 a,b,month,error=period(); data=coupon_data(); n=len(data); st=sum(r[3] for r in data); pa=sum(r[4] for r in data); net=pa-st; wins=sum(r[2]=='выигрыш' for r in data); losses=sum(r[2]=='проигрыш' for r in data); refunds=sum(r[2]=='возврат' for r in data)
 money=lambda x:f'{x/100:,.2f} ₽'.replace(',',' '); tone=lambda x:'pos' if x>0 else 'neg' if x<0 else ''; signed=lambda x:('+' if x>0 else '')+money(x)
 items=[('Чистый результат',signed(net),tone(net)),('ROI',f'{net/st*100:+.2f}%' if st else '—',tone(net)),('Всего купонов',n,''),('Процент заходов',f'{wins/(wins+losses)*100:.2f}%' if wins+losses else '—',''),('Выиграно',wins,'pos'),('Проиграно',losses,'neg'),('Возвраты',refunds,''),('Средний коэффициент',f'{sum(Decimal(r[5]) for r in data)/n:.2f}' if n else '—',''),('Сумма ставок',money(st),'neg'),('Выплаты',money(pa),'pos'),('Средняя ставка',money(st/n) if n else '—',''),('Ординары / экспрессы',f'{sum(r[1]=="ординар" for r in data)} / {sum(r[1]=="экспресс" for r in data)}','')]
 with db() as c: values=c.execute('SELECT DISTINCT substr(dt,1,7) FROM coupons ORDER BY 1 DESC').fetchall()
 months=[(v,f'{MONTH_NAMES[int(v[5:7])-1]} {v[:4]}') for v, in values]; params={'month':month} if month else {'from':a,'to':b}
 return render_template_string(COUPON_HTML,data=data,items=items,money=money,tone=tone,signed=signed,months=months,month=month,start=a,end=b,error=error,today=date.today().isoformat(),msg=request.args.get('msg',''),export_url=url_for('coupon_export',**params))

COUPON_HTML=HTML.split('<main>',1)[0].replace('@media(max-width:600px){main{padding:16px}h1{font-size:30px}.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.tile,form,.notice{padding:12px}.value{font-size:20px;overflow-wrap:anywhere}input,select{max-width:100%;min-width:0}td,th{padding:8px}table{font-size:13px}body{overflow-wrap:anywhere}}', '@media(max-width:600px){main{padding:16px}h1{font-size:30px}.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.tile,form,.notice{padding:12px}.value{font-size:20px;overflow-wrap:anywhere}input,select{max-width:100%;min-width:0}td,th{padding:8px}table{font-size:13px}body{overflow-wrap:anywhere}} .coupon-cards{display:none}.coupon-card{background:#1b2330;border:1px solid #303d50;border-radius:14px;padding:14px;margin-bottom:12px}.coupon-top{display:flex;justify-content:space-between;gap:10px;align-items:flex-start;margin-bottom:10px}.coupon-date{font-weight:700}.badge{display:inline-block;padding:4px 8px;border-radius:999px;border:1px solid #43536b;background:#273548;font-size:12px}.coupon-meta{display:flex;flex-wrap:wrap;gap:8px;margin-top:6px}.coupon-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px 14px}.coupon-field{min-width:0}.coupon-label{color:#9ba9bd;font-size:12px;margin-bottom:4px}.coupon-value{font-size:18px;font-weight:700;line-height:1.2}.coupon-value.small{font-size:16px}.desktop-table{display:block}.mobile-history{display:none}@media(max-width:760px){.desktop-table{display:none}.mobile-history{display:block}.coupon-cards{display:block}}')+'''<main><h1>StatsBet</h1><p class="muted">Финансовый журнал · версия 0.6.1</p><nav class="actions"><a class="btn" href="/">Баланс · ПК</a><a class="btn active" href="/coupons">Купоны · Телефон</a></nav><form id="coupon-import" action="/coupons/import" method="post" enctype="multipart/form-data"><b>Импорт рассчитанных купонов</b><p class="muted">BetBoom → История → Рассчитанные. Загружайте только рублёвые купоны. Делайте скриншоты с нахлёстом. Используйте оригиналы из приложения «Фото», не уменьшенные копии. Дата берётся из имени файла или метаданных снимка, а если их нет — из поля ниже.</p><input type="file" name="files" multiple required accept=".png,.jpg,.jpeg,.zip"><label class="label">Дата создания снимков</label><input type="date" name="capture" value="{{today}}" required><button>Импортировать</button><p id="busy" hidden>Распознавание выполняется… <progress></progress></p></form>{% if msg %}<p class="notice">{{msg}}</p>{% endif %}<h2>Период</h2><div class="periods"><form action="/coupons" method="get"><label class="label">Месяц</label><select name="month" onchange="this.form.submit()"><option value="">Все месяцы</option>{% for key,label in months %}<option value="{{key}}" {% if key==month %}selected{% endif %}>{{label}}</option>{% endfor %}</select><noscript><button>Показать</button></noscript></form><form action="/coupons" method="get"><label class="label">Произвольный период</label><input type="date" name="from" value="{{start}}"><input type="date" name="to" value="{{end}}"><button>Применить</button><a class="btn" href="/coupons">Сбросить</a>{% if not error %}<a class="btn" href="{{export_url}}">CSV для Excel</a>{% endif %}</form></div>{% if error %}<p class="notice neg">{{error}}</p>{% endif %}<h2>Статистика купонов</h2><p class="muted">Только импортированные рассчитанные купоны. Не суммируется с балансом. Процент заходов = выигрыши / (выигрыши + проигрыши); возвраты исключены.</p><div class="grid">{% for label,value,cls in items %}<div class="tile"><div class="muted">{{label}}</div><div class="value {{cls}}">{{value}}</div></div>{% endfor %}</div><h2>История · {{data|length}}</h2><div class="desktop-table scroll"><table><tr><th>Дата и время</th><th>Тип</th><th>Результат</th><th>Ставка</th><th>Выплата</th><th>Коэф.</th><th>Прибыль</th></tr>{% for d,k,o,st,pa,od in data %}<tr><td>{{d.replace('T',' ')}}</td><td>{{k|capitalize}}</td><td class="{{'pos' if o=='выигрыш' else 'neg' if o=='проигрыш' else ''}}">{{o|capitalize}}</td><td>{{money(st)}}</td><td>{{money(pa)}}</td><td>{{od.replace('.',',')}}</td><td class="{{tone(pa-st)}}">{{signed(pa-st)}}</td></tr>{% endfor %}</table></div><div class="mobile-history coupon-cards">{% for d,k,o,st,pa,od in data %}<div class="coupon-card"><div class="coupon-top"><div><div class="coupon-date">{{d.replace('T',' ')}}</div><div class="coupon-meta"><span class="badge">{{k|capitalize}}</span><span class="badge {{'pos' if o=='выигрыш' else 'neg' if o=='проигрыш' else ''}}">{{o|capitalize}}</span></div></div><div class="coupon-value {{tone(pa-st)}}">{{signed(pa-st)}}</div></div><div class="coupon-grid"><div class="coupon-field"><div class="coupon-label">Ставка</div><div class="coupon-value small">{{money(st)}}</div></div><div class="coupon-field"><div class="coupon-label">Выплата</div><div class="coupon-value small">{{money(pa)}}</div></div><div class="coupon-field"><div class="coupon-label">Коэффициент</div><div class="coupon-value small">{{od.replace('.',',')}}</div></div><div class="coupon-field"><div class="coupon-label">Прибыль</div><div class="coupon-value small {{tone(pa-st)}}">{{signed(pa-st)}}</div></div></div></div>{% endfor %}</div><script>
(()=>{
const form=document.getElementById('coupon-import'), busy=document.getElementById('busy');
if(!form || !window.fetch) return;
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const read=async r=>{let v; try{v=await r.json()}catch{throw Error('Сервер не ответил корректно (HTTP '+r.status+').')} if(!r.ok)throw Error(v.message||('HTTP '+r.status));return v};
form.addEventListener('submit',async e=>{
 const files=Array.from(form.elements.files.files); if(!files.length)return;
 e.preventDefault(); const button=form.querySelector('button'); const capture=form.elements.capture.value;
 if(files.some(f=>! /\\.(png|jpe?g)$/i.test(f.name))){busy.hidden=false;busy.textContent='Для последовательного импорта выберите фотографии PNG или JPEG, не ZIP. Распакуйте архив перед загрузкой.';return;}
 button.disabled=true;busy.hidden=false;busy.setAttribute('role','status');busy.setAttribute('aria-live','polite');
 const counts={added:0,dups:0,skipped:0,rejected:0}; let finished=0;const warnings=[];
 const summary=()=>`Добавлено: ${counts.added}. Дубликаты: ${counts.dups}. Неполные или нераспознанные карточки: ${counts.skipped}. Отклонено файлов: ${counts.rejected}.`;
 try{
  for(const file of files){
   busy.textContent=`Загрузка ${finished+1} из ${files.length}… ${summary()}`;
   const fd=new FormData();fd.append('files',file,file.name);fd.append('capture',capture);
   const job=await read(await fetch('/coupons/jobs',{method:'POST',body:fd,credentials:'same-origin',cache:'no-store'}));
   busy.textContent=`Распознавание ${finished+1} из ${files.length}… Не закрывайте страницу. ${summary()}`;
   let result;
   for(;;){await wait(2500);result=await read(await fetch('/coupons/jobs/'+encodeURIComponent(job.id),{credentials:'same-origin',cache:'no-store'}));if(result.state!=='running')break;}
   for(const k of Object.keys(counts))counts[k]+=result[k]||0;
   if(result.message)warnings.push(file.name+': '+result.message);
   finished++;
  }
  const url=new URL('/coupons',location.origin);url.searchParams.set('msg',summary()+' '+warnings.join(' ').slice(0,600)); location.assign(url.href);
 }catch(err){busy.textContent=`Импорт остановлен. Завершено ${finished} из ${files.length}. ${summary()} ${err.message} Уже сохранённые записи останутся в базе. Можно повторить загрузку.`;button.disabled=false;}
});
})();
</script><h2>Настройки</h2><form action="/coupons/clear" method="post" onsubmit="return confirm('Удалить только историю купонов? Баланс останется.')"><button>Очистить купоны</button></form><h2>Резервная копия</h2><p class="muted">Переносит баланс и купоны вместе. Существующие записи не удаляются.</p><p><a class="btn" href="/backup">Скачать резервную копию JSON</a></p><form action="/restore" method="post" enctype="multipart/form-data" onsubmit="return confirm('Добавить записи из резервной копии?')"><input type="file" name="backup" accept=".json" required><button>Восстановить копию</button></form></main></html>'''

@app.get('/backup')
def backup():
 import json
 with db() as c:
  obj={'version':1,'ops':c.execute('SELECT * FROM ops ORDER BY dt').fetchall(),'coupons':c.execute('SELECT * FROM coupons ORDER BY dt').fetchall()}
 return Response(json.dumps(obj,ensure_ascii=False),mimetype='application/json',headers={'Content-Disposition':'attachment; filename=statsbet-backup.json','Cache-Control':'no-store'})

@app.post('/restore')
def restore():
 import json
 try:
  raw=request.files['backup'].read(10*1024*1024+1)
  if len(raw)>10*1024*1024: raise ValueError()
  obj=json.loads(raw)
  if obj['version']!=1: raise ValueError()
  ops,coupons=obj['ops'],obj['coupons']
  if not isinstance(ops,list) or not isinstance(coupons,list) or len(ops)+len(coupons)>100000: raise ValueError()
  def valid_date(d):
   return isinstance(d,str) and datetime.fromisoformat(d).isoformat(timespec='minutes')==d
  def valid_money(x): return type(x) is int and abs(x)<10**12
  for d,k,v in ops:
   if not valid_date(d) or k not in ('прогноз','транзакция') or not valid_money(v) or not v: raise ValueError()
  for d,k,o,st,pa,od in coupons:
   if not valid_date(d) or k not in ('ординар','экспресс') or o not in ('выигрыш','проигрыш','возврат') or not valid_money(st) or not valid_money(pa) or st<=0 or pa<0 or not isinstance(od,str) or not re.fullmatch(r'\d{1,8}(?:\.\d{1,6})?',od) or Decimal(od)<1: raise ValueError()
   if (o=='проигрыш' and pa!=0) or (o=='возврат' and pa!=st) or (o=='выигрыш' and pa<st): raise ValueError()
  added=0
  with db() as c:
   for row in ops: added+=c.execute('INSERT INTO ops VALUES (?,?,?) ON CONFLICT DO NOTHING',row).rowcount
   for row in coupons: added+=c.execute('INSERT INTO coupons VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING',row).rowcount
  return redirect(url_for('dashboard',msg=f'Восстановление: добавлено {added}, повторов {len(ops)+len(coupons)-added}.'),code=303)
 except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):
  return redirect(url_for('dashboard',msg='Некорректная резервная копия. Данные не изменены.'),code=303)

def configure_phone_auth(password):
 import hmac
 @app.before_request
 def local_auth():
  auth=request.authorization
  if not auth or auth.username!='statsbet' or not hmac.compare_digest((auth.password or '').encode(),password.encode()):
   return Response('Authentication required',401,{'WWW-Authenticate':'Basic realm="StatsBet"'})
  if request.method=='POST' and request.headers.get('Origin') not in (request.host_url.rstrip('/'),):
   return Response('Invalid origin',403)

if __name__=='__main__':
 import webbrowser,threading,sys
 phone='--phone' in sys.argv
 if phone:
  from phone_setup import ask_password,lan_address
  ip=lan_address()
  try:
   password=ask_password(ip)
  except Exception as exc:
   raise SystemExit(f'Cannot open password window: {exc}. Install Python with Tcl/Tk support.')
  if password is None: raise SystemExit('Startup cancelled.')
  configure_phone_auth(password)
  print('Private Wi-Fi only. Do not expose port 8765 to the Internet.',flush=True)
  if ip: print(f'Phone: http://{ip}:8765/coupons  Login: statsbet',flush=True)
  else: print('Use your PC IPv4 address (ipconfig), port 8765.',flush=True)
 else:
  threading.Timer(1,lambda:webbrowser.open('http://127.0.0.1:8765')).start()
 app.run(host='0.0.0.0' if phone else '127.0.0.1',port=8765,debug=False)
