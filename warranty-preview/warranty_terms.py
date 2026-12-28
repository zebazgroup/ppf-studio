"""PPF options and customer-facing warranty labels."""

FILMS = {
    'clear_ppf': 'Clear PPF|PPF شەفاف|فيلم PPF شفاف',
    'matte_clear_ppf': 'Matte clear PPF|PPF شەفافی مات|فيلم PPF شفاف مطفي',
    'matte_black_ppf': 'Matte black PPF|PPF ڕەشی مات|فيلم PPF أسود مطفي',
}

PACKAGES = {
    'full_vehicle_ppf': ('Full vehicle|هەموو ئۆتۆمبێل|حماية السيارة بالكامل', 120),
    'front_shield_ppf': ('Front shield only|تەنها درعی پێشەوە|الدرع الأمامي فقط', 12),
    'bonnet_fenders_bumper_ppf': ('Bonnet, fenders and bumper|بۆنێت، چەمەلاغەکان و دەعامی|غطاء المحرك والرفارف والصدام', 120),
}

TERMS = {
    12: '1 year|١ ساڵ|سنة واحدة',
    120: '10 years|١٠ ساڵ|١٠ سنوات',
}


def localize(text, lang):
    index = {'en': 0, 'ckb': 1, 'ar': 2}.get(lang, 0)
    return text.split('|')[index]


def warranty_term(months, lang):
    label = TERMS.get(months)
    return localize(label, lang) if label else ''


def customer_details(row, lang):
    coverage = PACKAGES.get(row['coverage'])
    film = FILMS.get(row['film'])
    specifications = {spec['label']: spec['value'] for spec in row.get('specifications', ())}
    return {
        'film': localize(film, lang) if film else row['film'],
        'coverage': localize(coverage[0], lang) if coverage else row['coverage'],
        'warranty_term': warranty_term(row.get('warranty_months'), lang),
        'model_year': specifications.get('Model Year', ''),
        'paint_color': row.get('paint_color', ''),
    }
