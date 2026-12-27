"""Decode vehicle specifications from vPIC or a verified catalog pattern."""

import requests


VPIC_URL = 'https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinExtended/'
METADATA = {
    'Additional Error Text', 'Error Code', 'Error Text', 'Possible Values',
    'Suggested VIN', 'Vehicle Descriptor', 'VIN',
}
UNAVAILABLE = {'n/a', 'not applicable', 'not available', 'not reported'}
CATALOG_PATTERNS = {
    # VIN prefix: https://toyota-epc.aftermarketcatalog.com/vehicle/GR/781370/info
    # GRJ79 engine: https://toyotamanuals.com.au/docs/landcruiser-70-series-body-builders-guide-jan-07-current/#page=12
    'JTFBU71J': {
        'Make': 'Toyota',
        'Model': 'Land Cruiser 79',
        'Series': 'GRJ79',
        'Body Class': 'Pickup',
        'Engine Model': '1GR-FE',
        'Displacement (L)': '4.0',
        'Engine Number of Cylinders': '6',
        'Fuel Type - Primary': 'Gasoline',
        'Data source': 'Toyota parts catalog and Toyota technical guide',
    },
}


def decode(vin):
    """Decode the vehicle pattern without sending its unique serial number."""
    # Position 9 is the check digit. Positions 12–14 identify the maker when
    # the WMI ends in 9, so retain them only for those low-volume VINs.
    end = 14 if vin[2] == '9' else 11
    pattern = vin[:8] + '*' + vin[9:end]
    response = requests.get(VPIC_URL + pattern, params={'format': 'json'},
                            timeout=(2, 4), allow_redirects=False)
    response.raise_for_status()
    payload = response.json()
    results = payload.get('Results') if isinstance(payload, dict) else None
    if not isinstance(results, list):
        raise ValueError('Invalid vPIC response')

    specifications = {}
    codes = set()
    for result in results:
        if not isinstance(result, dict):
            continue
        label, value = result.get('Variable'), result.get('Value')
        if not isinstance(label, str) or not isinstance(value, str):
            continue
        label, value = label.strip(), value.strip()
        if label == 'Error Code':
            codes.update(code.strip() for code in value.split(',') if code.strip())
        if label and label not in METADATA and value and value.casefold() not in UNAVAILABLE:
            specifications[label] = value

    make, model = specifications.get('Make'), specifications.get('Model')
    # Code 6 is expected for the deliberately incomplete VIN pattern.
    matched = bool(make and model and codes and codes <= {'0', '6'})
    catalog = CATALOG_PATTERNS.get(vin[:8])
    if not matched and catalog:
        return {
            'status': 'catalog_match',
            'model': f"{catalog['Make']} {catalog['Model']}",
            'specifications': [{'label': label, 'value': value} for label, value in catalog.items()],
        }
    return {
        'status': 'matched' if matched else 'partial' if specifications else 'not_found',
        'model': f'{make} {model}' if matched else None,
        'specifications': [{'label': label, 'value': value} for label, value in specifications.items()],
    }
