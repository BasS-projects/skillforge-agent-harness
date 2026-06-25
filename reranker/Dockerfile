FROM python:3.12-slim
WORKDIR /app
ENV HF_HOME=/models
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
# Pre-download the default model during build to avoid runtime download
RUN python -c "from sentence_transformers import CrossEncoder; CrossEncoder('BAAI/bge-reranker-base')"
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app /models

USER appuser
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
