FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir flask 'psycopg[binary]' pillow waitress reportlab arabic-reshaper python-bidi requests email-validator
COPY delivery.py Vazirmatn.ttf app.py ./
COPY static static
COPY templates templates
CMD ["python","app.py"]
