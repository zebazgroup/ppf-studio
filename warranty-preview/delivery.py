"""Private warranty documents and outbound delivery adapters."""
import base64
import io
import logging
import lzma
import os
import smtplib
import ssl
import time
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
from itertools import groupby
from pathlib import Path
from threading import Lock
from xml.etree import ElementTree

import arabic_reshaper
import requests
from bidi import algorithm as bidi_order
from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing
from reportlab.graphics.svgpath import SvgPath
from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import ShapedStr, TTFont, shapeStr
from reportlab.pdfgen.canvas import Canvas
import warranty_email
from warranty_terms import customer_details

pdfmetrics.registerFont(TTFont('Vazir', str(Path(__file__).with_name('Vazirmatn.ttf'))))
KURDISH_PDF_FONT = None
# The warranty service supplies the NRT Regular font as a runtime asset.
font_data = os.environ.get('WARRANTY_NRT_FONT_XZ_B64')
if font_data:
    KURDISH_PDF_FONT = 'WarrantyNRT'
    font = TTFont(KURDISH_PDF_FONT, io.BytesIO(lzma.decompress(base64.b64decode(font_data, validate=True))))
    if not font.shapable:
        raise RuntimeError('Kurdish PDF font requires HarfBuzz shaping')
    pdfmetrics.registerFont(font)
PDF_LOCK = Lock()
logo_svg = ElementTree.parse(Path(__file__).parent / 'static' / 'zebaz-logo.svg').getroot()
_, _, LOGO_WIDTH, LOGO_HEIGHT = map(float, logo_svg.attrib['viewBox'].split())
LOGO_PATH = logo_svg.find('{*}path').attrib['d']
STAMP_COLOR = '#b61e22'
FILENAME = 'ZEBAZ-Warranty.pdf'
PRIVATE_EMAIL_SETTINGS = ('PRIVATE_EMAIL_USER', 'PRIVATE_EMAIL_APP_PASSWORD')
SETTINGS = {
    'email': ('RESEND_API_KEY', 'WARRANTY_FROM'),
    'whatsapp': ('WA_TOKEN', 'WA_PHONE_ID', 'WA_TEMPLATE', 'WA_LANGUAGE'),
}


def private_email_configured():
    return all(os.getenv(key, '').strip() for key in PRIVATE_EMAIL_SETTINGS)


def configured(channel):
    return (channel == 'email' and private_email_configured()) or all(
        os.getenv(key, '').strip() for key in SETTINGS[channel])


def kurdish_text_runs(value, font_name, size):
    """Shape logical text runs after resolving their visual order."""
    layout = bidi_order.get_empty_storage()
    layout['base_level'] = bidi_order.get_base_level(value)
    bidi_order.get_embedding_levels(value, layout)
    bidi_order.explicit_embed_and_overrides(layout)
    bidi_order.resolve_weak_types(layout)
    bidi_order.resolve_neutral_types(layout, debug=False)
    bidi_order.resolve_implicit_levels(layout, debug=False)
    bidi_order.reorder_resolved_levels(layout, debug=False)
    for level, group in groupby(layout['chars'], key=lambda entry: entry['level']):
        chars = list(group)
        if level % 2 and any(entry['orig'] in ('AL', 'R') for entry in chars):
            logical = ''.join(entry['ch'] for entry in reversed(chars))
            visual = shapeStr(logical, font_name, size, force=True)
        elif level % 2:
            visual = ''.join(bidi_order.MIRRORED.get(entry['ch'], entry['ch']) for entry in chars)
        else:
            # Numeric runs are LTR even when the digits belong to the Arabic script.
            visual = ''.join(entry['ch'] for entry in chars)
        width = (sum(item.x_advance for item in visual.__shapeData__) * size / 1000
                 if isinstance(visual, ShapedStr) else pdfmetrics.stringWidth(visual, font_name, size))
        yield visual, width


def certificate(row):
    # HarfBuzz adds shaped glyphs to the shared ReportLab font during rendering.
    with PDF_LOCK:
        return render_certificate(row)


def draw_logo(pdf, x, y, width, color):
    scale = width / LOGO_WIDTH
    height = LOGO_HEIGHT * scale
    drawing = Drawing(width, height)
    drawing.translate(0, height)
    drawing.scale(scale, -scale)
    drawing.add(SvgPath(LOGO_PATH, fillColor=HexColor(color), strokeColor=None))
    renderPDF.draw(drawing, pdf, x, y)


def draw_stamp(pdf):
    pdf.saveState()
    pdf.translate(297.5, 64)
    pdf.rotate(-9)
    pdf.setStrokeColor(STAMP_COLOR)
    pdf.setLineWidth(1.3)
    pdf.roundRect(-69, -20, 138, 40, 5, stroke=1, fill=0)
    pdf.setLineWidth(0.45)
    pdf.roundRect(-66, -17, 132, 34, 4, stroke=1, fill=0)
    draw_logo(pdf, -57, -11, 114, STAMP_COLOR)
    pdf.restoreState()


def render_certificate(row):
    output = io.BytesIO()
    pdf = Canvas(output, pagesize=(595, 842))
    pdf.setTitle('ZEBAZ PPF Warranty')
    pdf.setAuthor('ZEBAZ PPF')
    language = row['pdf_lang']
    locale = {'en': 0, 'ckb': 1, 'ar': 2}[language]
    kurdish_font = KURDISH_PDF_FONT if language == 'ckb' else None
    font_name = kurdish_font or 'Vazir'
    row = {**row, **customer_details(row, language)}

    def label(words):
        return words.split('|')[locale]

    def layout(value, size):
        if kurdish_font:
            return list(kurdish_text_runs(value, kurdish_font, size))
        visual = bidi_order.get_display(arabic_reshaper.reshape(value))
        return [(visual, pdfmetrics.stringWidth(visual, font_name, size))]

    def text(x, y, value, size=13, color='#171b22', right=False):
        value = str(value)
        runs = layout(value, size)
        if right:
            x -= sum(width for _, width in runs)
        pdf.setFont(font_name, size)
        pdf.setFillColor(color)
        if kurdish_font:
            # Preserve logical text for readers that use PDF ActualText.
            pdf.addLiteral(f'/Span <</ActualText <FEFF{value.encode("utf-16-be").hex()}>>> BDC')
        for visual, width in runs:
            pdf.drawString(x, y, visual)
            x += width
        if kurdish_font:
            pdf.addLiteral('EMC')

    def heading():
        pdf.setFillColor('#11151a')
        pdf.rect(0, 690, 595, 152, stroke=0, fill=1)
        pdf.setFillColor('#e73430')
        pdf.rect(0, 686, 595, 4, stroke=0, fill=1)
        draw_logo(pdf, 42, 764, 185, '#ffffff')
        text(552, 780, 'zebazppf.com', 12, '#eeeeee', True)
        text(42, 721, label('Warranty certificate|بڕوانامەی گەرەنتی|شهادة الضمان'), 28, '#ffffff')

    heading()
    fields = [
        ('model', 'Vehicle|ئۆتۆمبێل|السيارة'),
        ('model_year', 'Model year|ساڵی مۆدێل|سنة الموديل'),
        ('paint_color', 'Paint color|ڕەنگی ئۆتۆمبێل|لون السيارة'),
        ('vin', 'VIN|ژمارەی شاسی|رقم الهيكل'),
        ('film', 'Protection film|PPF|فيلم الحماية'),
        ('coverage', 'Coverage|داپۆشین|التغطية'),
        ('warranty_term', 'Warranty term|ماوەی گەرەنتی|مدة الضمان'),
        ('installed', 'Installation date|بەرواری دامەزراندن|تاريخ التركيب'),
        ('expires', 'Expiry date|کۆتایی گەرەنتی|تاريخ الانتهاء'),
    ]
    y = 645
    for key, title in fields:
        if not row[key]:
            continue
        lines = ['']
        for ch in ' '.join(str(row[key]).split()):
            if sum(width for _, width in layout(lines[-1]+ch, 14)) > 505:
                lines.append('')
            lines[-1] += ch
        if y - 19 * len(lines) < 110:
            pdf.showPage()
            heading()
            y = 645
        text(42, y, label(title), 12, '#626975')
        for line in lines:
            y -= 19
            text(552, y, line, 14, right=True)
        pdf.setStrokeColor('#d8dce1')
        pdf.line(42, y-13, 552, y-13)
        y -= 38
    draw_stamp(pdf)
    text(42, 64, label('Verify your VIN at|بۆ پشکنینی ژمارەی شاسی|للتحقق من رقم الهيكل'), 12)
    text(552, 64, 'https://zebazppf.com', 14, STAMP_COLOR, True)
    pdf.save()
    return output.getvalue()


def submit_private_email(row, pdf):
    sender = Address(display_name='ZEBAZ PPF', addr_spec=os.environ['PRIVATE_EMAIL_USER'].strip())
    message = EmailMessage()
    message['From'] = sender
    message['To'] = Address(addr_spec=row['email'])
    subject, plain, formatted = warranty_email.content(row)
    message['Subject'] = subject
    message['Date'] = formatdate(usegmt=True)
    message['Message-ID'] = f"<{row['delivery_key']}@{sender.domain}>"
    message.set_content(plain)
    message.add_alternative(formatted, subtype='html')
    message.get_body(('html',)).add_related(warranty_email.LOGO, maintype='image', subtype='png',
                                            cid=f'<{warranty_email.LOGO_CID}>', disposition='inline')
    message.add_attachment(pdf, maintype='application', subtype='pdf', filename=FILENAME)

    smtp = smtplib.SMTP_SSL('mail.privateemail.com', 465, timeout=15,
                            context=ssl.create_default_context())
    try:
        smtp.login(sender.addr_spec, os.environ['PRIVATE_EMAIL_APP_PASSWORD'].strip())
        return not smtp.send_message(message)
    finally:
        # Delivery is decided by the DATA response, independent of connection teardown.
        smtp.close()


def submit(channel, row, pdf):
    if channel == 'email':
        if private_email_configured():
            return submit_private_email(row, pdf)
        subject, plain, formatted = warranty_email.content(row)
        response = requests.post('https://api.resend.com/emails', timeout=15,
            headers={'Authorization': 'Bearer '+os.environ['RESEND_API_KEY'],
                     'Idempotency-Key': row['delivery_key']},
            json={'from': os.environ['WARRANTY_FROM'], 'to': [row['email']],
                  'subject': subject, 'text': plain, 'html': formatted,
                  'attachments':[
                      {'filename':FILENAME,'content':base64.b64encode(pdf).decode()},
                      {'filename':'ZEBAZ.png','content':base64.b64encode(warranty_email.LOGO).decode(),
                       'content_type':'image/png','content_id':warranty_email.LOGO_CID},
                  ]})
        response.raise_for_status()
        return bool(response.json()['id'])
    base = 'https://graph.facebook.com/v23.0/' + os.environ['WA_PHONE_ID']
    headers = {'Authorization': 'Bearer '+os.environ['WA_TOKEN']}
    upload = requests.post(base+'/media', headers=headers, timeout=15,
                           data={'messaging_product':'whatsapp','type':'application/pdf'},
                           files={'file':(FILENAME,pdf,'application/pdf')})
    upload.raise_for_status()
    document = {'id':upload.json()['id'],'filename':FILENAME}
    response = requests.post(base+'/messages', headers=headers, timeout=15, json={
        'messaging_product':'whatsapp','to':row['whatsapp'],'type':'template',
        'template':{'name':os.environ['WA_TEMPLATE'],'language':{'code':os.environ['WA_LANGUAGE']},
                    'components':[{'type':'header','parameters':[{'type':'document','document':document}]}]}})
    response.raise_for_status()
    return bool(response.json()['messages'][0]['id'])


def process_one(db):
    # Commit the claim before calling a provider. Never retry ambiguous sends automatically.
    with db() as c:
        c.execute("""UPDATE vehicles SET
            email_state=CASE WHEN email_state='sending' THEN 'failed' ELSE email_state END,
            wa_state=CASE WHEN wa_state='sending' THEN 'failed' ELSE wa_state END
            WHERE claimed_at < now()-interval '5 minutes'
            AND (email_state='sending' OR wa_state='sending')""")
        row = c.execute("""SELECT vin,model,film,coverage,installed,expires,email,whatsapp,
            pdf_lang,delivery_key,email_state,wa_state,paint_color,specifications,warranty_months FROM vehicles
            WHERE NOT archived AND (email_state='queued' OR wa_state='queued')
            ORDER BY installed FOR UPDATE SKIP LOCKED LIMIT 1""").fetchone()
        if not row:
            return False
        column, channel = ('email_state','email') if row['email_state']=='queued' else ('wa_state','whatsapp')
        c.execute(f"UPDATE vehicles SET {column}='sending',claimed_at=now() WHERE vin=%s", (row['vin'],))
    state = 'failed'
    try:
        if submit(channel, row, certificate(row)):
            state = 'accepted'
    except Exception:
        logging.warning('Warranty submission unconfirmed for %s', channel)
    with db() as c:
        c.execute(f"UPDATE vehicles SET {column}=%s WHERE vin=%s AND delivery_key=%s",
                  (state,row['vin'],row['delivery_key']))
    return True


def run(db):
    while True:
        try:
            if process_one(db):
                continue
        except Exception:
            logging.error('Warranty queue unavailable')
        time.sleep(5)
