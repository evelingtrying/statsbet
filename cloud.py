"""Cloud-only entrypoint. Fail closed if secrets or durable storage are missing."""
import os, hmac
from urllib.parse import urlsplit
from flask import request, Response
from werkzeug.middleware.proxy_fix import ProxyFix
from app import app

password=os.environ.get('STATSBET_PASSWORD','')
origin=os.environ.get('RENDER_EXTERNAL_URL',os.environ.get('STATSBET_ORIGIN','')).rstrip('/')
parts=urlsplit(origin)
if len(password)<20 or not os.environ.get('DATABASE_URL') or parts.scheme!='https' or not parts.netloc or parts.path or parts.query or parts.fragment:
    raise RuntimeError('Configure STATSBET_PASSWORD (20+ characters), DATABASE_URL and HTTPS origin before launching.')
app.wsgi_app=ProxyFix(app.wsgi_app,x_proto=1)
app.config['MAX_CONTENT_LENGTH']=30*1024*1024
@app.get('/healthz')
def health(): return 'OK'
@app.before_request
def protect():
    if request.endpoint=='health': return
    auth=request.authorization
    if not auth or auth.username!='statsbet' or not hmac.compare_digest((auth.password or '').encode(),password.encode()):
        return Response('Authentication required',401,{'WWW-Authenticate':'Basic realm="StatsBet", charset="UTF-8"'})
    if request.method=='POST' and request.headers.get('Origin')!=origin:
        return Response('Invalid origin',403)
@app.after_request
def headers(r):
    r.headers['Cache-Control']='no-store'
    r.headers['X-Content-Type-Options']='nosniff'
    r.headers['X-Frame-Options']='DENY'
    r.headers['Referrer-Policy']='no-referrer'
    r.headers['Strict-Transport-Security']='max-age=31536000'
    return r
