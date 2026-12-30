FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements/base.txt requirements/matching.txt requirements/
RUN pip install --no-cache-dir -r requirements/base.txt
# Used only by the worker, for course-material comparison.
RUN pip install --no-cache-dir -r requirements/matching.txt

COPY . .
# Placeholder values for this build step only. Nothing connects to a database here.
RUN DJANGO_SECRET_KEY=build-only RECORD_KEY=build-only DATABASE_URL=postgres://build/build \
    python manage.py collectstatic --noinput

RUN useradd --system --no-create-home app && mkdir -p /data && chown app /data
ENV PRIVATE_FILES_ROOT=/data/files CHAIN_EXPORT_FILE=/data/chain/latest_hash.jsonl \
    EMBEDDING_MODEL_DIR=/data/models/all-MiniLM-L6-v2 HF_HOME=/data/models/cache \
    FACE_DETECTOR_FILE=/data/models/face_detection_yunet_2023mar.onnx
USER app

EXPOSE 8000
# Threads let slow uploads continue without blocking everyone else.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000", \
     "--worker-class", "gthread", "--workers", "2", "--threads", "8"]
