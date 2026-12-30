FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir 'psycopg[binary]==3.3.11'
COPY app.py factory.py index.html ./
CMD ["python", "-Bu", "app.py"]
