FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY delivery.py vin_specs.py warranty_email.py warranty_terms.py Vazirmatn.ttf app.py ./
COPY static static
COPY templates templates
CMD ["python","app.py"]
