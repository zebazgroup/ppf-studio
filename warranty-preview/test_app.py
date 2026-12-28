"""Run with TEST_DATABASE_URL pointing at a disposable local Postgres database."""
import io
import os
import secrets
from unittest.mock import patch

import psycopg
import requests
from PIL import Image
from werkzeug.security import generate_password_hash
import app


def test_workflow():
    check_private_email_delivery()
    check_kurdish_pdf_text()
    url = os.environ['TEST_DATABASE_URL']
    schema = 'test_' + secrets.token_hex(8)
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute('CREATE SCHEMA ' + schema)
        try:
            with patch.dict(os.environ, DATABASE_URL=url, PGOPTIONS='-c search_path='+schema,
                            ADMIN_PASSWORD_HASH=generate_password_hash('test-only')):
                workflow()
        finally:
            connection.execute('DROP SCHEMA ' + schema + ' CASCADE')


def workflow():
    app.init()
    client = app.app.test_client()
    health = client.get('/healthz')
    assert health.status_code == 200 and health.json == {'status': 'ok'}
    assert health.headers['Cache-Control'] == 'no-store'
    with patch('app.db', side_effect=psycopg.OperationalError('private details')):
        unhealthy = client.get('/healthz')
        assert unhealthy.status_code == 503 and unhealthy.json == {'status': 'unavailable'}
    canonical = client.get('/?lang=ar&next=%2F', base_url='https://www.zebazppf.com')
    assert canonical.status_code == 308
    assert canonical.location == 'https://zebazppf.com/?lang=ar&next=%2F'
    assert client.get('/?lang=ar', base_url='https://zebazppf.com').status_code == 200

    def post(path, **data):
        return client.post('/admin'+path,data=dict(csrf=token,**data)).status_code

    token = ''
    assert post('/save') == 401
    assert post('/vin-specs', vin='5UXWX7C50BA000001') == 401
    client.get('/admin')
    with client.session_transaction() as s:
        token = s['csrf']
    assert post('',password='wrong') == 403
    assert post('',password='test-only') == 303
    assert post('/delete') == 403
    assert post('/vin-specs', vin='5UXWX7C50BA000001') == 403
    with client.session_transaction() as s:
        token = s['csrf']
    vin = '5UXWX7C50BA003456'
    snapshot = check_vin_specs(client, token, vin)
    assert post('/warranty-defaults', film='Studio Film', coverage='front_shield_ppf', price='99.50') == 400
    assert post('/warranty-defaults', film='matte_clear_ppf', coverage='front_shield_ppf', price='99.50') == 303
    page = client.get('/admin?lang=en').text
    assert 'data-months="12" selected' in page and 'value="matte_clear_ppf" selected' in page and 'value="99.50"' in page
    assert '<option value="Pearl white">' in page and 'list=vehicle-colors' in page
    assert app.add_months(app.datetime.date(2024, 2, 29), 12) == app.datetime.date(2025, 2, 28)
    record = dict(vin=vin,owner='Private',phone='567890',film='clear_ppf',
                  model='<script>',coverage='full_vehicle_ppf',installed='2024-01-01',expires='2099-01-01',
                  price='123.45',paint_color='Pearl white over burgundy')
    finances = dict(ppf_cost='46.58', amount_received='91.27')
    def verify(lang='en'):
        return client.post('/api/verify?lang='+lang,json={'vin':record['vin']})
    assert verify().status_code == 404
    assert post('/save',**dict(record,coverage='unknown package')) == 400
    assert post('/save',**dict(record,paint_color='')) == 400
    assert post('/save',**dict(record,paint_color='x'*81)) == 400
    assert post('/save',**dict(record,vin='5UXWX7C50BA000001'),vin_snapshot=snapshot) == 400
    assert post('/save',**record,vin_snapshot='tampered') == 400
    assert post('/save',**record,photo=(io.BytesIO(b'bad'),'bad.jpg')) == 400
    assert post('/save',**record,email='bad')==400
    assert post('/save',**record,whatsapp='bad')==400
    assert post('/save',**record,ppf_cost='-1') == 400
    assert post('/save',**record,amount_received='4.999') == 400
    assert client.post('/admin/certificate',data={'vin':record['vin']}).status_code==403
    with open('static/1.webp','rb') as f:
        assert post('/save',**record,**finances,photo=(f,'a.webp'),vin_snapshot=snapshot) == 303
    admin_page = client.get('/admin?lang=en')
    assert admin_page.headers['Cache-Control'] == 'no-store'
    for field, value in finances.items():
        assert f'name="{field}" value="{value}"' in admin_page.text
    visitor = app.app.test_client()
    assert visitor.post('/admin/save', data={**record, **finances}).status_code == 401
    assert visitor.post('/admin/delete', data={'vin':vin}).status_code == 401
    assert all(value not in visitor.get('/admin').text for value in finances.values())
    app.init()
    assert post('/save',**record)==409
    assert client.get('/api/gallery').json==[]
    private_path = '/admin/vehicle-photo/'+app.photo_key(vin)+'/1'
    assert client.get(private_path).mimetype == 'image/jpeg'
    assert app.app.test_client().get(private_path).status_code == 401
    assert client.get('/photo/'+app.photo_key(vin)+'/1').status_code == 404
    public = verify().json
    assert public['active'] and public['expires']=='2034-01-01'
    assert public['coverage']=='Full vehicle' and public['film']=='Clear PPF' and public['warranty_term']=='10 years'
    assert public['model_year']=='2011' and public['paint_color']=='Pearl white over burgundy'
    assert verify('ckb').json['warranty_term']=='١٠ ساڵ'
    assert verify('ar').json['film']=='فيلم PPF شفاف'
    import delivery
    settings={name:'test' for keys in delivery.SETTINGS.values() for name in keys}
    dest=dict(email='demo@example.com',whatsapp='07501234567',send_email='on',send_whatsapp='on')
    with patch.dict(os.environ,settings), patch('delivery.requests.post') as send:
        assert post('/save',**record,edit='1',**dest)==303
        assert post('/save',**record,edit='1',**dest)==423
        send.return_value.json.return_value={'id':'ok','messages':[{'id':'accepted'}]}
        with patch('delivery.certificate', wraps=delivery.certificate) as renderer:
            assert delivery.process_one(app.db)
            assert not ({'price', *finances} & renderer.call_args.args[0].keys())
        assert send.call_args.kwargs['json']['to']==['demo@example.com']
        resend_email = send.call_args.kwargs['json']
        assert '١٠ ساڵ' in resend_email['text'] and 'lang="ckb"' in resend_email['html']
        assert resend_email['attachments'][0]['filename'] == 'ZEBAZ-Warranty.pdf'
        assert 'cid:' + resend_email['attachments'][1]['content_id'] in resend_email['html']
        assert delivery.process_one(app.db)
        assert send.call_args.kwargs['json']['to']=='9647501234567'
        assert send.call_count==3 and not delivery.process_one(app.db)
        assert 'email' not in verify().json and 'whatsapp' not in verify().json
        for lang in ['ckb','ar','en']:
            assert client.get('/admin?lang='+lang).status_code==200
            assert post('/save',**record,edit='1',pdf_lang=lang,**dest)==303
            send.side_effect=TimeoutError()
            assert delivery.process_one(app.db) and delivery.process_one(app.db)
            assert 'Unconfirmed' in client.get('/admin?lang=en').text
            with patch('delivery.certificate', wraps=delivery.certificate) as renderer:
                doc = client.post('/admin/certificate', data={'csrf': token, 'vin': record['vin']})
                assert not ({'price', *finances} & renderer.call_args.args[0].keys())
            assert doc.data.startswith(b'%PDF') and doc.headers['Cache-Control']=='no-store'
    front = dict(record, coverage='front_shield_ppf', film='matte_clear_ppf', installed='2024-02-29')
    assert post('/save',**front,edit='1',amount_received='101.23')==303
    page = client.get('/admin?lang=en').text
    assert 'name="ppf_cost" value="46.58"' in page
    assert 'name="amount_received" value="101.23"' in page
    public = verify().json
    assert public['expires']=='2025-02-28' and public['warranty_term']=='1 year'
    assert public['film']=='Matte clear PPF' and public['coverage']=='Front shield only'
    front_kit = dict(record, coverage='bonnet_fenders_bumper_ppf', film='matte_black_ppf', installed='2001-04-13')
    def upload(size, orientation=1, minimum_size=0):
        stream = io.BytesIO()
        exif = Image.Exif()
        exif[274] = orientation
        Image.new('RGB', size, '#e73430').save(stream, 'JPEG', exif=exif)
        if stream.tell() < minimum_size:
            stream.write(bytes(minimum_size - stream.tell()))
        stream.seek(0)
        return stream, 'vehicle.jpg'

    assert post('/save',**front_kit,edit='1',photo_2=upload((300,400)),
                photo_3=(io.BytesIO(b'bad'),'bad.jpg')) == 400
    assert post('/save',**front_kit,edit='1',photo_2=upload((300,400), minimum_size=8388609)) == 413
    assert client.get('/admin/vehicle-photo/'+app.photo_key(vin)+'/2').status_code == 404
    assert post('/save',**front_kit,edit='1',published='on',
                photo_2=upload((2400,1600), orientation=6, minimum_size=4500000),
                photo_3=upload((1920,640), minimum_size=4500000)) == 303
    public = verify().json
    assert not public['active'] and public['expires']=='2011-04-13' and public['warranty_term']=='10 years'
    assert public['coverage']=='Bonnet, fenders and bumper' and public['film']=='Matte black PPF'
    gallery=client.get('/api/gallery')
    assert gallery.json[0]['last4']=='3456'
    assert gallery.json[0]['photo_slots']==[1,2,3]
    for key in ['owner','phone','vin','price']:
        assert record[key] not in gallery.text + verify().text
    assert not (finances.keys() & gallery.json[0].keys())
    assert not (finances.keys() & public.keys())
    assert all(value not in gallery.text + verify().text for value in ('46.58','101.23'))
    path='/photo/'+gallery.json[0]['photo_id']
    assert client.get(path).data.startswith(b'\xff\xd8')
    for slot, expected in [(2,(800,1200)),(3,(1600,533))]:
        image = client.get(f'{path}/{slot}')
        assert image.status_code == 200 and image.mimetype == 'image/jpeg'
        with Image.open(io.BytesIO(image.data)) as fitted:
            assert fitted.size == expected and not fitted.getexif()
    assert client.get(f'{path}/4').status_code == 404
    assert post('/customer',old_owner='Private',old_phone='567890',owner='Edited',phone='123')==303
    assert post('/expense',amount='-5',description='test',day='2025-01-01')==400
    assert post('/expense',amount='5',description='test',day='2025-01-01')==303
    for lang in ['en','ar','ckb']:
        page=client.get('/admin?lang='+lang).text
        assert 'Edited' in page and '$118.45' in page and '&lt;script&gt;' in page
        assert 'Pearl white over burgundy' in page and 'Engine Number of Cylinders' in page
    assert 'specifications' not in verify().json and 'specifications' not in gallery.json[0]
    with app.db() as connection:
        connection.execute("UPDATE vehicles SET email_state='sending',wa_state='queued' WHERE vin=%s", (vin,))
    assert post('/delete',vin=vin) == 423
    assert verify().status_code == 200 and client.get(path).status_code == 200
    with app.db() as connection:
        connection.execute("UPDATE vehicles SET email_state='queued' WHERE vin=%s", (vin,))
    assert post('/delete',vin=record['vin'])==303
    assert post('/delete',vin=vin) == 303
    assert post('/save',**record,edit='1') == 404
    assert verify().status_code==client.get(path).status_code==404
    assert client.get(f'{path}/3').status_code == client.get(private_path).status_code == 404
    assert '$118.45' in client.get('/admin').text
    with app.db() as connection:
        archived = connection.execute('SELECT archived, published, ppf_cost, amount_received, email_state, wa_state FROM vehicles WHERE vin=%s', (vin,)).fetchone()
    assert archived['archived'] and not archived['published']
    assert str(archived['ppf_cost']) == '46.58' and str(archived['amount_received']) == '101.23'
    assert archived['email_state'] == archived['wa_state'] == ''
    assert post('/logout')==303
    assert post('/expense')==401
    assert post('/certificate')==401
    for _ in range(40):
        response=verify()
    assert response.status_code==429
    with app.db() as connection:
        rows = connection.execute('SELECT event FROM admin_audit ORDER BY id').fetchall()
    events = [row['event'] for row in rows]
    assert events[0] == 'sign_in' and events.count('sign_in') == 1
    assert events.count('vehicle_saved') == 7
    assert events.count('certificate_download') == 3
    assert events.count('email_queued') == events.count('whatsapp_queued') == 4
    assert events[-3:] == ['customer_updated', 'expense_recorded', 'vehicle_archived']


def check_kurdish_pdf_text():
    import delivery

    font_name = delivery.KURDISH_PDF_FONT or 'Vazir'
    for text, left_to_right in (
        ('١٠ ساڵ', '١٠'),
        ('ڕەشی مات ٢٠٢٦', '٢٠٢٦'),
        ('Toyota 79 (ڕەنگی سپی)', 'Toyota 79'),
    ):
        runs = list(delivery.kurdish_text_runs(text, font_name, 14))
        assert left_to_right in ''.join(visual for visual, _ in runs)
        assert all(width > 0 for _, width in runs)


def check_private_email_delivery():
    import delivery

    sender = 'manager@example.com'
    recipient = 'customer@example.net'
    row = {'delivery_key': 'warranty-test', 'email': recipient, 'pdf_lang': 'en', 'warranty_months': 120}
    pdf = b'%PDF-1.4 test certificate'
    with patch.dict(os.environ, PRIVATE_EMAIL_USER=sender,
                    PRIVATE_EMAIL_APP_PASSWORD='test-only'):
        assert delivery.configured('email')
        with patch('delivery.smtplib.SMTP_SSL') as smtp_ssl, patch('delivery.requests.post') as post:
            smtp = smtp_ssl.return_value
            smtp.send_message.return_value = {}
            assert delivery.submit('email', row, pdf)
            assert smtp_ssl.call_args.args == ('mail.privateemail.com', 465)
            assert smtp_ssl.call_args.kwargs['context'].check_hostname
            smtp.login.assert_called_once_with(sender, 'test-only')
            message, = smtp.send_message.call_args.args
            assert message['From'].addresses[0].addr_spec == sender
            assert message['To'].addresses[0].addr_spec == recipient
            assert message['Message-ID'] == '<warranty-test@example.com>'
            assert '10 years' in message.get_body(('plain',)).get_content()
            html = message.get_body(('html',)).get_content()
            logo, = [part for part in message.walk() if part.get_content_type() == 'image/png']
            assert f'cid:{logo["Content-ID"].strip("<>")}' in html
            assert logo.get_content_disposition() == 'inline'
            assert logo.get_payload(decode=True).startswith(b'\x89PNG\r\n\x1a\n')
            attachment, = message.iter_attachments()
            assert attachment.get_filename() == 'ZEBAZ-Warranty.pdf'
            assert attachment.get_content_type() == 'application/pdf'
            assert attachment.get_payload(decode=True) == pdf
            smtp.close.assert_called_once()
            post.assert_not_called()

    for language, short_term, long_term in (
        ('en', '1 year', '10 years'),
        ('ckb', '١ ساڵ', '١٠ ساڵ'),
        ('ar', 'سنة واحدة', '١٠ سنوات'),
    ):
        row['pdf_lang'] = language
        _, short, html = delivery.warranty_email.content(dict(row, warranty_months=12))
        _, long, _ = delivery.warranty_email.content(row)
        assert short_term in short and short_term in html and long_term not in short
        assert long_term in long
        assert f'dir="{"ltr" if language == "en" else "rtl"}"' in html
        _, legacy, _ = delivery.warranty_email.content(dict(row, warranty_months=None))
        assert short_term not in legacy and long_term not in legacy


def check_vin_specs(client, token, vin):
    path = '/admin/vin-specs'

    def lookup(vin):
        return client.post(path, data={'vin': vin, 'csrf': token})

    with patch('vin_specs.requests.get') as get:
        assert lookup('123').status_code == 400
        get.assert_not_called()
        values = {
            'Error Code': '6', 'Error Text': 'Incomplete VIN', 'Vehicle Descriptor': '5UXWX7C5*BA',
            'Make': 'BMW', 'Model': 'X3', 'Model Year': '2011', 'Doors': '4',
            'Fuel Type - Primary': 'Gasoline', 'Engine Number of Cylinders': '6',
            'Plant Country': 'UNITED STATES (USA)', 'Transmission Style': 'Not Applicable',
        }
        result = get.return_value.json
        result.return_value = {'Results': [{'Variable': k, 'Value': v} for k, v in values.items()]}
        match = lookup(vin.lower())
        assert match.status_code == 200 and match.headers['Cache-Control'] == 'no-store'
        assert match.json['status'] == 'matched' and match.json['model'] == 'BMW X3'
        snapshot = match.json['snapshot']
        specs = {item['label']: item['value'] for item in match.json['specifications']}
        assert specs == {k: v for k, v in values.items() if k not in {
            'Error Code', 'Error Text', 'Vehicle Descriptor', 'Transmission Style'}}
        assert get.call_args.args[0].endswith('/5UXWX7C5*BA')
        assert get.call_args.kwargs['allow_redirects'] is False
        assert lookup('1T9ABCD10BA123456').status_code == 200
        assert get.call_args.args[0].endswith('/1T9ABCD1*BA123')

        result.return_value = {'Results': [
            {'Variable': 'Error Code', 'Value': '6, 7'}, {'Variable': 'Make', 'Value': 'BMW'},
            {'Variable': 'Model', 'Value': 'X3'},
        ]}
        partial = lookup(vin)
        assert partial.json['status'] == 'partial' and partial.json['model'] is None
        result.return_value = {'Results': []}
        assert lookup(vin).json == {'status': 'not_found', 'model': None, 'specifications': []}
        toyota_vin = 'JTFBU71J8J7000001'
        catalog = lookup(toyota_vin)
        assert catalog.status_code == 200 and catalog.json['status'] == 'catalog_match'
        assert catalog.json['model'] == 'Toyota Land Cruiser 79'
        assert {item['label']: item['value'] for item in catalog.json['specifications']} == {
            'Make': 'Toyota', 'Model': 'Land Cruiser 79', 'Series': 'GRJ79',
            'Body Class': 'Pickup', 'Engine Model': '1GR-FE', 'Displacement (L)': '4.0',
            'Engine Number of Cylinders': '6', 'Fuel Type - Primary': 'Gasoline',
            'Data source': 'Toyota parts catalog and Toyota technical guide',
        }
        assert lookup('JTFBU72J8J7000001').json['status'] == 'not_found'
        result.return_value = {'Results': [
            {'Variable': 'Error Code', 'Value': '6'}, {'Variable': 'Make', 'Value': 'Toyota'},
            {'Variable': 'Model', 'Value': 'Land Cruiser'}, {'Variable': 'Model Year', 'Value': '2018'},
        ]}
        assert lookup(toyota_vin).json['status'] == 'matched'
        result.return_value = {'unexpected': 'body'}
        assert lookup(vin).status_code == 503
        get.side_effect = requests.Timeout('upstream failure with private details')
        unavailable = lookup(vin)
        assert unavailable.status_code == 503 and unavailable.json == {'status': 'unavailable'}
    return snapshot


if __name__=='__main__':
    test_workflow()
    print('Workflow passed')
