# Container image for cloud hosting (Render, Railway, Fly.io, Azure, a VM with Docker, ...)
#   docker build -t receiving-inspection .
#   docker run -p 8000:8000 -v inspection-data:/data -e SECRET_KEY=... receiving-inspection
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server ./server
COPY web ./web
COPY serve.py .

# The database and every uploaded file live here: mount a PERSISTENT volume on /data
ENV DATA_DIR=/data PORT=8000 PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8000

RUN useradd --create-home appuser && mkdir -p /data && chown appuser /data
USER appuser

CMD ["python", "serve.py"]
