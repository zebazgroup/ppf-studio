import datetime
import hmac
import io
import os
import re
import secrets
import threading
from calendar import monthrange
from decimal import Decimal

import delivery
import vin_specs
import warranty_terms
from email_validator import validate_email, EmailNotValidError
import psycopg
import requests
from flask import Flask, abort, jsonify, redirect, render_template, request, send_file, session
from itsdangerous import BadData, URLSafeTimedSerializer
from PIL import Image, ImageOps
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from werkzeug.security import check_password_hash

app = Flask(__name__)
session_secret = os.environ.get('SESSION_SECRET')
app.secret_key = session_secret or os.urandom(32)
PHOTO_LIMIT = 8 * 1024 * 1024
PHOTO_FIELDS = ('photo', 'photo_2', 'photo_3')
PHOTO_FLAGS = ', '.join(f'{field} IS NOT NULL AS has_{field}' for field in PHOTO_FIELDS)
app.config.update(MAX_CONTENT_LENGTH=PHOTO_LIMIT, SESSION_COOKIE_SECURE=True,
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict',
                  PERMANENT_SESSION_LIFETIME=datetime.timedelta(minutes=30))
VIN = re.compile('[A-HJ-NPR-Z0-9]{17}')
vin_snapshot = URLSafeTimedSerializer(app.secret_key, salt='vehicle-specifications')


def db():
    return psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row, connect_timeout=6)


def init():
    with db() as c:
        c.execute("""
        CREATE TABLE IF NOT EXISTS vehicles(
            vin text PRIMARY KEY, owner text NOT NULL, phone text NOT NULL,
            model text NOT NULL, film text NOT NULL, coverage text NOT NULL,
            installed date NOT NULL, expires date NOT NULL,
            price numeric(12,2) NOT NULL CHECK(price>=0), photo bytea);
        CREATE TABLE IF NOT EXISTS expenses(
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            description text NOT NULL, amount numeric(12,2) NOT NULL CHECK(amount>=0),
            day date NOT NULL DEFAULT CURRENT_DATE);
        ALTER TABLE vehicles ADD COLUMN IF NOT EXISTS published boolean NOT NULL DEFAULT false;
        ALTER TABLE vehicles ADD COLUMN IF NOT EXISTS archived boolean NOT NULL DEFAULT false;
        ALTER TABLE vehicles
            ADD COLUMN IF NOT EXISTS photo_2 bytea,
            ADD COLUMN IF NOT EXISTS photo_3 bytea,
            ADD COLUMN IF NOT EXISTS ppf_cost numeric(12,2) CHECK (ppf_cost>=0),
            ADD COLUMN IF NOT EXISTS amount_received numeric(12,2) CHECK (amount_received>=0),
            ADD COLUMN IF NOT EXISTS paint_color text NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS specifications jsonb NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN IF NOT EXISTS warranty_months smallint,
            ADD COLUMN IF NOT EXISTS email text NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS whatsapp text NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS pdf_lang text NOT NULL DEFAULT 'ckb',
            ADD COLUMN IF NOT EXISTS claimed_at timestamptz,
            ADD COLUMN IF NOT EXISTS delivery_key text NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS email_state text NOT NULL DEFAULT '',
            ADD COLUMN IF NOT EXISTS wa_state text NOT NULL DEFAULT '';
        CREATE TABLE IF NOT EXISTS request_counts(
            client text PRIMARY KEY, started timestamptz NOT NULL, hits integer NOT NULL);
        CREATE TABLE IF NOT EXISTS admin_audit(
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            event text NOT NULL);
        CREATE TABLE IF NOT EXISTS warranty_defaults(
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            film text NOT NULL, coverage text NOT NULL,
            price numeric(12,2) NOT NULL CHECK (price>=0));
        """)


def audit(connection, event):
    connection.execute('INSERT INTO admin_audit(event) VALUES (%s)', (event,))


@app.after_request
def headers(response):
    response.headers.update({
        'Content-Security-Policy': "default-src 'self'; img-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        'Referrer-Policy': 'no-referrer',
        'X-Content-Type-Options': 'nosniff',
        'Strict-Transport-Security': 'max-age=31536000'
    })
    if request.endpoint != 'static':
        response.headers['Cache-Control'] = 'no-store'
    return response


def limit(maximum):
    ip = request.headers.get('X-Real-IP', request.remote_addr)
    with db() as c:
        c.execute("DELETE FROM request_counts WHERE started < now()-interval '5 minutes'")
        hits = c.execute("""INSERT INTO request_counts VALUES(%s,now(),1)
            ON CONFLICT(client) DO UPDATE SET hits=request_counts.hits+1 RETURNING hits""",
            (request.path + str(ip)[:64],)).fetchone()['hits']
    if hits > maximum:
        abort(429)


@app.context_processor
def locale():
    lang = request.args.get('lang', 'ckb')
    langs = ['en', 'ckb', 'ar']
    if lang not in langs:
        lang = 'en'
    return dict(lang=lang, t=lambda phrase: phrase.split('|')[langs.index(lang)],
                today=datetime.date.today())


@app.get('/')
def home():
    return render_template('index.html')


@app.get('/healthz')
def health():
    try:
        with db() as c:
            c.execute('SELECT 1')
    except psycopg.Error as error:
        app.logger.warning('Database readiness check failed (%s)', type(error).__name__)
        return jsonify(status='unavailable'), 503
    return jsonify(status='ok')


@app.get('/api/gallery')
def gallery():
    with db() as c:
        rows = c.execute(f"""SELECT model,right(vin,4) AS last4,{PHOTO_FLAGS},vin
            FROM vehicles WHERE published AND NOT archived ORDER BY installed DESC LIMIT 100""").fetchall()
    for row in rows:
        row['photo_id'] = photo_key(row.pop('vin'))
        row['photo_slots'] = photo_slots(row)
        row['has_photo'] = bool(row['photo_slots'])
    return jsonify(rows)


def photo_slots(row):
    return [slot for slot, field in enumerate(PHOTO_FIELDS, 1) if row.pop(f'has_{field}')]


def photo_key(vin):
    return hmac.digest(app.secret_key if isinstance(app.secret_key, bytes) else app.secret_key.encode(),
                       vin.encode(), 'sha256').hex()


def vehicle_photo(key, slot, *, published):
    if not re.fullmatch('[0-9a-f]{64}', key):
        abort(404)
    if slot is None:
        column = 'coalesce(photo, photo_2, photo_3)'
    elif 1 <= slot <= len(PHOTO_FIELDS):
        column = PHOTO_FIELDS[slot - 1]
    else:
        abort(404)
    visibility = 'published AND NOT archived' if published else 'NOT archived'
    with db() as c:
        for row in c.execute(f'SELECT vin FROM vehicles WHERE {visibility}'):
            if hmac.compare_digest(photo_key(row['vin']), key):
                result = c.execute(f'SELECT {column} AS image FROM vehicles WHERE vin=%s AND {visibility}',
                                   (row['vin'],)).fetchone()
                if result and result['image']:
                    return send_file(io.BytesIO(result['image']), mimetype='image/jpeg')
                break
    abort(404)


@app.get('/photo/<key>', defaults={'slot': None})
@app.get('/photo/<key>/<int:slot>')
def photo(key, slot):
    return vehicle_photo(key, slot, published=True)


@app.get('/admin/vehicle-photo/<key>/<int:slot>')
def admin_photo(key, slot):
    if not session.get('admin'):
        abort(401)
    return vehicle_photo(key, slot, published=False)


@app.post('/api/verify')
def verify():
    limit(40)
    body = request.get_json(silent=True)
    vin = str(body.get('vin','')).upper().strip() if isinstance(body, dict) else ''
    if not VIN.fullmatch(vin):
        abort(400)
    with db() as c:
        row = c.execute("""SELECT model,film,coverage,installed,expires,right(vin,4) AS last4,
            paint_color,specifications,warranty_months
            FROM vehicles WHERE vin=%s AND NOT archived""", (vin,)).fetchone()
    if not row:
        abort(404)
    row['active'] = row['installed'] <= datetime.date.today() <= row['expires']
    row.update(warranty_terms.customer_details(row, request.args.get('lang', 'en')))
    del row['specifications'], row['warranty_months']
    for field in ('installed','expires'):
        row[field] = row[field].isoformat()
    return jsonify(row)


@app.before_request
def protect():
    if request.host.split(':', 1)[0].lower() == 'www.zebazppf.com':
        path = request.full_path if request.query_string else request.path
        return redirect('https://zebazppf.com' + path, 308)
    if request.path.startswith('/admin') and request.method == 'POST':
        if request.path != '/admin' and not session.get('admin'):
            abort(401)
        if request.endpoint == 'save':
            request.max_content_length = len(PHOTO_FIELDS) * PHOTO_LIMIT + 1024 * 1024
        if not session.get('csrf') or not hmac.compare_digest(session['csrf'].encode(), request.form.get('csrf','').encode()):
            abort(403)


def back(anchor=""):
    lang = request.args.get('lang')
    return redirect('/admin?lang=' + (lang if lang in ('ckb','ar') else 'en')+anchor, 303)


@app.route('/admin', methods=['GET','POST'])
def admin():
    session.setdefault('csrf', secrets.token_hex(32))
    if request.method == 'POST':
        limit(10)
        password = os.environ.get('ADMIN_PASSWORD_HASH','')
        if not password or not check_password_hash(password,request.form.get('password','')):
            app.logger.warning('Admin sign-in failed')
            abort(403)
        with db() as c:
            audit(c, 'sign_in')
        session.clear()
        session.update(admin=True, csrf=secrets.token_hex(32))
        session.permanent = True
        return back()
    if not session.get('admin'):
        return render_template('login.html')
    with db() as c:
        rows = c.execute(f"""SELECT vin,owner,phone,email,whatsapp,email_state,wa_state,pdf_lang,model,film,coverage,
            installed,expires,price,ppf_cost,amount_received,published,paint_color,specifications,{PHOTO_FLAGS}
            FROM vehicles WHERE NOT archived ORDER BY installed DESC""").fetchall()
        expenses = c.execute('SELECT * FROM expenses ORDER BY day DESC,id DESC').fetchall()
        revenue = c.execute('SELECT coalesce(sum(price),0) AS total FROM vehicles').fetchone()['total']
        preset = c.execute('SELECT film,coverage,price FROM warranty_defaults WHERE singleton').fetchone()
    today = datetime.date.today()
    for row in rows:
        row['photo_slots'] = photo_slots(row)
        if row['photo_slots']:
            row['photo_id'] = photo_key(row['vin'])
    if preset:
        preset['expires'] = add_months(today, warranty_terms.PACKAGES[preset['coverage']][1])
    return render_template('admin.html', rows=rows, expenses=expenses, revenue=revenue, configured=delivery.configured,
                           saved=session.pop("saved",None), preset=preset or {}, today=today,
                           films=warranty_terms.FILMS, packages=warranty_terms.PACKAGES,
                           photo_fields=PHOTO_FIELDS, photo_limit=PHOTO_LIMIT,
                           cost=sum(e['amount'] for e in expenses))


def field(name, max_length=160):
    value = request.form[name].strip()
    if not value or len(value)>max_length or '\0' in value:
        abort(400)
    return value


@app.post('/admin/vin-specs')
def lookup_vin_specs():
    vin = field('vin').upper()
    if not VIN.fullmatch(vin):
        return jsonify(status='invalid_vin'), 400
    limit(30)
    try:
        result = vin_specs.decode(vin)
    except (requests.RequestException, ValueError):
        app.logger.warning('Vehicle specification provider unavailable')
        return jsonify(status='unavailable'), 503
    if result['specifications']:
        result['snapshot'] = vin_snapshot.dumps({'vin': vin, 'specifications': result['specifications']})
    return jsonify(result)


def saved_specs(vin):
    snapshot = request.form.get('vin_snapshot')
    if not snapshot:
        return None
    if len(snapshot) > 65536:
        abort(400)
    try:
        result = vin_snapshot.loads(snapshot, max_age=86400)
    except BadData:
        abort(400)
    if result['vin'] != vin:
        abort(400)
    return Jsonb(result['specifications'])


def money(name):
    value = field(name)
    if not re.fullmatch(r'[0-9]{1,10}(\.[0-9]{1,2})?', value):
        abort(400)
    return Decimal(value)


def optional_money(name, previous):
    value = request.form.get(name)
    if value is None and previous:
        return previous[name]
    return money(name) if value and value.strip() else None


def date(name):
    try:
        return datetime.date.fromisoformat(field(name))
    except ValueError:
        abort(400)


def add_months(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    month += 1
    return datetime.date(year, month, min(day.day, monthrange(year, month)[1]))


@app.post('/admin/warranty-defaults')
def update_warranty_defaults():
    film, coverage = field('film'), field('coverage')
    if film not in warranty_terms.FILMS or coverage not in warranty_terms.PACKAGES:
        abort(400)
    with db() as c:
        c.execute("""INSERT INTO warranty_defaults(film,coverage,price) VALUES(%s,%s,%s)
            ON CONFLICT (singleton) DO UPDATE SET film=excluded.film, coverage=excluded.coverage,
            price=excluded.price""", (film, coverage, money('price')))
        audit(c, 'warranty_defaults_updated')
    return back('#warranty-defaults')


@app.post('/admin/certificate')
def download():
    with db() as c:
        row = c.execute("""SELECT vin,model,film,coverage,installed,expires,pdf_lang,
            paint_color,specifications,warranty_months
            FROM vehicles WHERE vin=%s AND NOT archived""",(field('vin'),)).fetchone()
        if not row:
            abort(404)
        pdf = delivery.certificate(row)
        audit(c, 'certificate_download')
    return send_file(io.BytesIO(pdf), mimetype='application/pdf',
                     as_attachment=True, download_name=delivery.FILENAME)


def delivery_fields():
    email = request.form.get('email','').strip()
    if email:
        try:
            email = validate_email(email,check_deliverability=False,allow_smtputf8=False).normalized
        except EmailNotValidError:
            abort(400)
    wa = re.sub(r'[ ()-]','',request.form.get('whatsapp','').strip())
    if re.fullmatch(r'07[0-9]{9}',wa):
        wa = '964'+wa[1:]
    wa = wa.removeprefix('+')
    if wa and not re.fullmatch('[1-9][0-9]{7,14}',wa):
        abort(400)
    lang = request.form.get('pdf_lang','ckb')
    if lang not in ('en','ar','ckb'):
        abort(400)

    def status(channel, recipient):
        if 'send_'+channel not in request.form:
            return ''
        if not recipient or not delivery.configured(channel):
            abort(400)
        return 'queued'
    return (email,wa,lang,secrets.token_hex(16),status('email',email),status('whatsapp',wa))


def uploaded_photo(name):
    files = [file for file in request.files.getlist(name) if file.filename]
    if not files:
        return None
    if len(files) != 1:
        abort(400)
    stream = files[0].stream
    if stream.seek(0, io.SEEK_END) > PHOTO_LIMIT:
        abort(413)
    stream.seek(0)
    try:
        with Image.open(stream, formats=['JPEG', 'PNG', 'WEBP']) as image:
            if image.width * image.height > 24000000:
                abort(400)
            ImageOps.exif_transpose(image, in_place=True)
            image.thumbnail((1600, 1200))
            output = io.BytesIO()
            image.convert('RGB').save(output, 'JPEG', quality=88)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        abort(400)


@app.post('/admin/save')
def save():
    vin = field('vin').upper()
    if not VIN.fullmatch(vin):
        abort(400)
    installed = date('installed')
    film, coverage = field('film'), field('coverage')
    editing = bool(request.form.get('edit'))
    color = None if editing and not request.form.get('paint_color','').strip() else field('paint_color', 80)
    specs = saved_specs(vin)
    photos = tuple(uploaded_photo(name) for name in PHOTO_FIELDS)
    destinations = delivery_fields()
    with db() as c:
        previous = None
        if editing:
            previous = c.execute('''SELECT email_state,wa_state,film,coverage,warranty_months,ppf_cost,amount_received
                FROM vehicles WHERE vin=%s AND NOT archived FOR UPDATE''', (vin,)).fetchone()
            if not previous:
                abort(404)
            if any(previous[key] in ('queued','sending') for key in ('email_state','wa_state')):
                abort(423)
        if film not in warranty_terms.FILMS and (not previous or film != previous['film']):
            abort(400)
        if coverage in warranty_terms.PACKAGES:
            term = warranty_terms.PACKAGES[coverage][1]
            try:
                expires = add_months(installed, term)
            except ValueError:
                abort(400)
        elif previous and coverage == previous['coverage']:
            term, expires = previous['warranty_months'], date('expires')
            if expires < installed:
                abort(400)
        else:
            abort(400)
        values = (field('owner'),field('phone'),field('model'),film,coverage,
                  installed, expires, money('price'), 'published' in request.form, *photos, term,
                  optional_money('ppf_cost', previous), optional_money('amount_received', previous))
        if editing:
            if not c.execute("""UPDATE vehicles SET owner=%s,phone=%s,model=%s,film=%s,coverage=%s,
                installed=%s,expires=%s,price=%s,published=%s,photo=coalesce(%s,photo),
                photo_2=coalesce(%s,photo_2),photo_3=coalesce(%s,photo_3),
                warranty_months=%s,ppf_cost=%s,amount_received=%s,
                paint_color=coalesce(%s,paint_color),specifications=coalesce(%s,specifications)
                WHERE vin=%s AND NOT archived""", values+(color,specs,vin)).rowcount:
                abort(404)
        elif not c.execute("""INSERT INTO vehicles(owner,phone,model,film,coverage,installed,
            expires,price,published,photo,photo_2,photo_3,warranty_months,ppf_cost,amount_received,paint_color,specifications,vin)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,coalesce(%s,'[]'::jsonb),%s)
            ON CONFLICT DO NOTHING""",values+(color,specs,vin)).rowcount:
            abort(409)
        c.execute("""UPDATE vehicles SET email=%s, whatsapp=%s, pdf_lang=%s,
            delivery_key=%s,email_state=%s,wa_state=%s WHERE vin=%s""", destinations+(vin,))
        audit(c, 'vehicle_saved')
        if destinations[4]:
            audit(c, 'email_queued')
        if destinations[5]:
            audit(c, 'whatsapp_queued')
    session["saved"] = vin
    return back("#saved")


@app.post('/admin/delete')
def delete():
    vin = field('vin').upper()
    if not VIN.fullmatch(vin):
        abort(400)
    with db() as c:
        vehicle = c.execute('''SELECT email_state,wa_state FROM vehicles
            WHERE vin=%s AND NOT archived FOR UPDATE''', (vin,)).fetchone()
        if not vehicle:
            return back()
        if 'sending' in (vehicle['email_state'], vehicle['wa_state']):
            abort(423)
        c.execute("""UPDATE vehicles SET archived=true,published=false,
            email_state=CASE WHEN email_state='queued' THEN '' ELSE email_state END,
            wa_state=CASE WHEN wa_state='queued' THEN '' ELSE wa_state END
            WHERE vin=%s""", (vin,))
        audit(c, 'vehicle_archived')
    return back()


@app.post('/admin/customer')
def customer():
    with db() as c:
        if c.execute('UPDATE vehicles SET owner=%s,phone=%s WHERE owner=%s AND phone=%s AND NOT archived',
                     (field('owner'),field('phone'),field('old_owner'),field('old_phone'))).rowcount:
            audit(c, 'customer_updated')
    return back()


@app.post('/admin/expense')
def expense():
    with db() as c:
        c.execute('INSERT INTO expenses(description,amount,day) VALUES(%s,%s,%s)',
                  (field('description'),money('amount'),date('day')))
        audit(c, 'expense_recorded')
    return back()


@app.post('/admin/logout')
def logout():
    session.clear()
    return back()


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(409)
@app.errorhandler(423)
@app.errorhandler(413)
@app.errorhandler(429)
@app.errorhandler(404)
def error(e):
    if request.path.startswith('/api/'):
        return jsonify(error=e.code), e.code
    return render_template('login.html', error=e.code), e.code


if __name__=='__main__':
    from waitress import serve
    if os.getenv('RAILWAY_ENVIRONMENT_NAME') == 'production' and not session_secret:
        raise RuntimeError('Set SESSION_SECRET in Railway before starting production')
    init()
    if any(delivery.configured(ch) for ch in delivery.SETTINGS):
        threading.Thread(target=delivery.run,args=(db,),daemon=True).start()
    serve(app,host='0.0.0.0',port=int(os.environ.get('PORT','8080')))
