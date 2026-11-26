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
