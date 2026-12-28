"""Localized, branded content for warranty emails."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from warranty_terms import warranty_term


DIRECTORY = Path(__file__).parent
LOGO = (DIRECTORY / 'static' / 'zebaz-email-logo.png').read_bytes()
LOGO_CID = 'zebaz-logo@zebazppf.com'
TEMPLATE = Environment(loader=FileSystemLoader(DIRECTORY / 'templates'), autoescape=True).get_template('warranty_email.html')
COPY = {
    'ckb': {
        'subject': 'ZEBAZ PPF | بڕوانامەی گەرەنتیی ئۆتۆمبێلەکەت',
        'heading': 'بەخێربێیت بۆ ژێر قەڵغانی پاراستنی ZEBAZ',
        'thanks': 'سوپاس بۆ هەڵبژاردنی ZEBAZ بۆ پاراستنی ئۆتۆمبێلەکەت.',
        'coverage': 'گەرەنتیی PPF بۆ ماوەی {term} ئەو بەشانەی ئۆتۆمبێلەکەت دەگرێتەوە کە لە بڕوانامەکەتدا دیاری کراون.',
        'legacy': 'بەشە پارێزراوەکان و ماوەی گەرەنتی لە بڕوانامەکەتدا دیاری کراون.',
        'attachment': 'بڕوانامەی گەرەنتییەکەت بە PDF هاوپێچ کراوە. تکایە بۆ داهاتوو بیپارێزە.',
        'support': 'هەوڵ دەدەین باشترین خزمەتگوزاریت پێشکەش بکەین. ئەگەر پرسیارێکت هەیە، وەڵامی ئەم ئیمەیڵە بدەوە.',
        'verify': 'پشکنینی گەرەنتی',
    },
    'ar': {
        'subject': 'ZEBAZ PPF | شهادة ضمان سيارتك',
        'heading': 'أهلًا بك تحت درع حماية ZEBAZ',
        'thanks': 'شكرًا لاختيارك ZEBAZ لحماية سيارتك.',
        'coverage': 'يمتد ضمان فيلم حماية الطلاء (PPF) لمدة {term} للأجزاء الموضّحة في شهادتك.',
        'legacy': 'تجد مدة الضمان والأجزاء المشمولة في شهادتك.',
        'attachment': 'أرفقنا شهادة الضمان بصيغة PDF. يُرجى الاحتفاظ بها للرجوع إليها عند الحاجة.',
        'support': 'نسعى إلى تقديم أفضل خدمة لك. إذا كان لديك أي سؤال، يسعدنا أن ترد على هذه الرسالة.',
        'verify': 'تحقق من الضمان',
    },
    'en': {
        'subject': 'ZEBAZ PPF | Your vehicle warranty certificate',
        'heading': 'Welcome to the ZEBAZ shield',
        'thanks': 'Thank you for choosing ZEBAZ to protect your vehicle.',
        'coverage': 'Your paint protection film (PPF) warranty lasts {term} and covers the areas listed in your certificate.',
        'legacy': 'Your certificate lists the warranty period and the areas covered.',
        'attachment': 'Your warranty certificate is attached as a PDF. Please keep it for your records.',
        'support': 'We look forward to taking care of your vehicle. If you have a question, just reply to this email.',
        'verify': 'Check your warranty',
    },
}


def content(row):
    language = row['pdf_lang']
    copy = COPY[language]
    term = warranty_term(row.get('warranty_months'), language)
    coverage = copy['coverage'].format(term=term) if term else copy['legacy']
    paragraphs = (copy['thanks'], coverage, copy['attachment'], copy['support'])
    url = f'https://zebazppf.com/?lang={language}#verify'
    plain = '\n\n'.join((copy['heading'], *paragraphs, copy['verify'] + '\n' + url, 'ZEBAZ PPF'))
    formatted = TEMPLATE.render(language=language, direction='ltr' if language == 'en' else 'rtl',
                                copy=copy, paragraphs=paragraphs, url=url, logo_cid=LOGO_CID)
    return copy['subject'], plain, formatted
