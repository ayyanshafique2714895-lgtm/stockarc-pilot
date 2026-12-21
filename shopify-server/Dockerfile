FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY check_https.py server.py shopify_sync.py planning.py forecast.py data_loader.py pdf_report.py dashboard.html ./
USER 65532:65532
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["sh","-c","exec python -m uvicorn server:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log --no-proxy-headers"]
