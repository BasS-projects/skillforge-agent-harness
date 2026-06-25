FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY km_exporter ./km_exporter
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /state /vault \
    && chown -R appuser:appuser /app /state /vault

USER appuser

CMD ["python", "-m", "km_exporter"]
