FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir flask 'psycopg[binary]' pillow waitress
COPY index.html app.py ./
CMD ["python","app.py"]
