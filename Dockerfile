FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system dashboard \
    && useradd --system --gid dashboard dashboard \
    && install -d -o dashboard -g dashboard /data

COPY app.py storage.py energy.py quality.py wsgi.py ./
COPY dashboard.html energy.html edit.html quality.html style.css *_model.json ./
COPY data ./data
USER dashboard

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/healthz', timeout=3).close()"]
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "2", "--preload", "--access-logfile", "-", "wsgi:application"]
