"""Run with TEST_DATABASE_URL pointing at a disposable local Postgres database."""
import io
import os
import secrets
from unittest.mock import patch

import psycopg
from werkzeug.security import generate_password_hash
import app


def test_workflow():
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
    def post(path, **data):
        return client.post('/admin'+path,data=dict(csrf=token,**data)).status_code

    token = ''
    assert post('/save') == 401
    client.get('/admin')
    with client.session_transaction() as s:
        token = s['csrf']
    assert post('',password='wrong') == 403
    assert post('',password='test-only') == 303
    assert post('/delete') == 403
    with client.session_transaction() as s:
        token = s['csrf']
    record = dict(vin='A1234567890123456',owner='Private',phone='567890',film='PPF',
                  model='<script>',coverage='Full',installed='2024-01-01',expires='2099-01-01',price='123.45')
    def verify():
        return client.post('/api/verify',json={'vin':record['vin']})
    assert verify().status_code == 404
    assert post('/save',**dict(record,expires='2020-01-01')) == 400
    assert post('/save',**record,photo=(io.BytesIO(b'bad'),'bad.jpg')) == 400
    with open('static/1.webp','rb') as f:
        assert post('/save',**record,photo=(f,'a.webp')) == 303
    app.init()
    assert post('/save',**record)==409
    assert client.get('/api/gallery').json==[]
    assert verify().json['active']
    assert post('/save',**dict(record,expires='2024-12-31'),edit='1',published='on')==303
    assert not verify().json['active']
    gallery=client.get('/api/gallery')
    assert gallery.json[0]['last4']=='3456'
    for key in ['owner','phone','vin','price']:
        assert record[key] not in gallery.text + verify().text
    path='/photo/'+gallery.json[0]['photo_id']
    assert client.get(path).data.startswith(b'\xff\xd8')
    assert post('/customer',old_owner='Private',old_phone='567890',owner='Edited',phone='123')==303
    assert post('/expense',amount='-5',description='test',day='2025-01-01')==400
    assert post('/expense',amount='5',description='test',day='2025-01-01')==303
    for lang in ['en','ar','ckb']:
        page=client.get('/admin?lang='+lang).text
        assert 'Edited' in page and '$118.45' in page and '&lt;script&gt;' in page
    assert post('/delete',vin=record['vin'])==303
    assert verify().status_code==client.get(path).status_code==404
    assert '$118.45' in client.get('/admin').text
    assert post('/logout')==303
    assert post('/expense')==401
    for _ in range(40):
        response=verify()
    assert response.status_code==429


if __name__=='__main__':
    test_workflow()
    print('Workflow passed')
