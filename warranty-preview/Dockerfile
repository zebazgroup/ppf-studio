FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir flask 'psycopg[binary]' pillow waitress
COPY app.py ./
COPY static static
COPY templates templates
CMD ["python","app.py"]
