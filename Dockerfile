FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=/srv
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir --retries 6 --timeout 120 -r requirements.txt
COPY app app
COPY .streamlit .streamlit
COPY scripts scripts
COPY models models
COPY data/manifest.json data/demo.json data/
RUN mkdir -p /srv/logs /srv/dagster
CMD ["uvicorn", "app.api:api", "--host", "0.0.0.0", "--port", "8000"]
