FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements/base.txt requirements/base.txt
RUN pip install --no-cache-dir -r requirements/base.txt

COPY . .
# Placeholder values for this build step only. Nothing connects to a database here.
RUN DJANGO_SECRET_KEY=build-only RECORD_KEY=build-only DATABASE_URL=postgres://build/build \
    python manage.py collectstatic --noinput

RUN useradd --system --no-create-home app && mkdir -p /data && chown app /data
ENV PRIVATE_FILES_ROOT=/data/files CHAIN_EXPORT_FILE=/data/chain/latest_hash.jsonl
USER app

EXPOSE 8000
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000"]
