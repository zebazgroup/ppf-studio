import os, hmac, datetime, re, base64
import psycopg
from psycopg.rows import dict_row
from flask import Flask, request, jsonify, send_file, session, abort, render_template_string
from werkzeug.security import check_password_hash
app=Flask(__name__)
app.secret_key=os.environ.get('SESSION_SECRET') or os.urandom(32)
app.config.update(MAX_CONTENT_LENGTH=8*1024*1024,SESSION_COOKIE_SECURE=True,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Strict')
def db():
    return psycopg.connect(os.environ['DATABASE_URL'],row_factory=dict_row)
def init():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS vehicles(vin text PRIMARY KEY, owner text NOT NULL, phone text NOT NULL, model text NOT NULL, film text NOT NULL, coverage text NOT NULL, installed date NOT NULL, expires date NOT NULL, price numeric(12,2) NOT NULL CHECK(price>=0), photo bytea); CREATE TABLE IF NOT EXISTS expenses(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, description text NOT NULL, amount numeric(12,2) NOT NULL CHECK(amount>=0), day date NOT NULL DEFAULT CURRENT_DATE)""")
def auth():
    if not session.get('admin'): abort(401)
def csrf():
    auth()
    if not hmac.compare_digest(session.get('csrf',''),request.form.get('csrf','')): abort(403)
@app.get('/')
def home(): return send_file('index.html')
@app.get('/api/gallery')
def gallery():
    with db() as c:
        rows=c.execute("SELECT model,right(vin,4) AS last4,photo IS NOT NULL AS has_photo,md5(vin) AS photo_id FROM vehicles ORDER BY installed DESC LIMIT 100").fetchall()
    return jsonify(rows)
@app.get('/photo/<key>')
def photo(key):
    import io
    with db() as c:
        r=c.execute("SELECT photo FROM vehicles WHERE md5(vin)=%s",(key,)).fetchone()
    if not r or not r['photo']: abort(404)
    return send_file(io.BytesIO(r['photo']),mimetype='image/jpeg')
@app.post('/api/verify')
def verify():
    vin=str((request.get_json(silent=True) or {}).get('vin','')).upper().strip()
    if not re.fullmatch('[A-HJ-NPR-Z0-9]{17}',vin): abort(400)
    with db() as c:
        r=c.execute("SELECT model,film,coverage,installed,expires,right(vin,4) AS last4 FROM vehicles WHERE vin=%s",(vin,)).fetchone()
    if not r: return jsonify(error='No warranty found'),404
    r['active']=r['installed']<=datetime.date.today()<=r['expires']
    return jsonify(r)
@app.route('/admin',methods=['GET','POST'])
def admin():
    import secrets
    if request.method=='POST':
        password=os.environ.get('ADMIN_PASSWORD_HASH','')
        if not password or not check_password_hash(password,request.form.get('password','')): abort(403)
        session.clear();session['admin']=True;session['csrf']=secrets.token_hex(32)
    if not session.get('admin'):
        return '<meta name="viewport" content="width=device-width"><h1>ZEBAZ PPF Admin</h1><form method="post"><input type="password" name="password" required placeholder="Password"><button>Sign in</button></form>'
    with db() as c:
        rows=c.execute('SELECT vin,owner,phone,model,film,coverage,installed,expires,price FROM vehicles ORDER BY installed DESC').fetchall()
        expenses=c.execute('SELECT * FROM expenses ORDER BY day DESC').fetchall()
    return render_template_string(TEMPLATE,rows=rows,expenses=expenses,csrf=session['csrf'],revenue=sum(r['price'] for r in rows),cost=sum(r['amount'] for r in expenses))
@app.post('/admin/save')
def save():
    csrf()
    from PIL import Image
    import io
    f=request.form;vin=f['vin'].upper().strip()
    if not re.fullmatch('[A-HJ-NPR-Z0-9]{17}',vin): abort(400)
    installed=datetime.date.fromisoformat(f['installed']);expires=datetime.date.fromisoformat(f['expires'])
    if expires<installed: abort(400)
    image=request.files.get('photo');data=None
    if image and image.filename:
        try:
            im=Image.open(image.stream);im.thumbnail((1600,1200));out=io.BytesIO();im.convert('RGB').save(out,'JPEG',quality=85);data=out.getvalue()
        except Exception: abort(400)
    with db() as c:
        c.execute("""INSERT INTO vehicles VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(vin) DO UPDATE SET owner=excluded.owner,phone=excluded.phone,model=excluded.model,film=excluded.film,coverage=excluded.coverage,installed=excluded.installed,expires=excluded.expires,price=excluded.price,photo=coalesce(excluded.photo,vehicles.photo)""",(vin,f['owner'],f['phone'],f['model'],f['film'],f['coverage'],installed,expires,f['price'],data))
    return redirect_admin()
@app.post('/admin/delete')
def delete():
    csrf()
    with db() as c: c.execute('DELETE FROM vehicles WHERE vin=%s',(request.form['vin'],))
    return redirect_admin()
@app.post('/admin/expense')
def expense():
    csrf()
    with db() as c: c.execute('INSERT INTO expenses(description,amount) VALUES(%s,%s)',(request.form['description'],request.form['amount']))
    return redirect_admin()
@app.post('/admin/logout')
def logout():
    csrf();session.clear();return redirect_admin()
def redirect_admin():
    from flask import redirect
    return redirect('/admin',303)
TEMPLATE="""<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><title>ZEBAZ Admin</title><style>body{background:#111;color:#eee;font:16px system-ui;max-width:1000px;margin:auto;padding:20px}h1,h2{color:#d8b878}input,button{padding:12px;margin:5px;background:#222;color:white;border:1px solid #777;border-radius:5px}button{background:#a78140;color:#111}form{display:flex;flex-wrap:wrap}article{border-bottom:1px solid #555;padding:15px;overflow-wrap:anywhere}</style><h1>ZEBAZ PPF | ADMIN</h1><p>Revenue: {{revenue}} USD · Expenses: {{cost}} USD · Difference: {{revenue-cost}} USD</p><form action=/admin/logout method=post><input type=hidden name=csrf value="{{csrf}}"><button>Sign out</button></form><h2>Register / update vehicle</h2><form action=/admin/save method=post enctype=multipart/form-data><input type=hidden name=csrf value="{{csrf}}">{% for k in ['vin','owner','phone','model','film','coverage'] %}<input name="{{k}}" placeholder="{{k}}" required>{% endfor %}<label>Installed <input type=date name=installed required></label><label>Expires <input type=date name=expires required></label><input type=number step=.01 min=0 name=price placeholder="Price USD" required><label>Photo <input type=file name=photo accept="image/*"></label><button>Save</button></form><h2>Vehicles</h2>{% for r in rows %}<article>{{r.model}} · {{r.vin}} · {{r.owner}} · {{r.phone}} · {{r.film}} · {{r.coverage}} · {{r.installed}} — {{r.expires}} · {{r.price}} USD<form method=post action=/admin/delete onsubmit="return confirm('Delete vehicle?')"><input type=hidden name=csrf value="{{csrf}}"><input type=hidden name=vin value="{{r.vin}}"><button>Delete</button></form></article>{% endfor %}<h2>Expenses</h2><form method=post action=/admin/expense><input type=hidden name=csrf value="{{csrf}}"><input name=description placeholder=Description required><input name=amount type=number min=0 step=.01 required><button>Add expense</button></form>{% for e in expenses %}<p>{{e.day}} · {{e.description}} · {{e.amount}} USD</p>{% endfor %}"""
if __name__=='__main__':
    init()
    from waitress import serve
    serve(app,host='0.0.0.0',port=int(os.environ.get('PORT','8080')))
