FROM python:3.12-slim
WORKDIR /service
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY migrations ./migrations
COPY scripts ./scripts
RUN useradd --uid 10001 documents && chown -R documents /service
USER documents
EXPOSE 8000
# Applies new migrations (safe when several pods start), then serves the API.
CMD ["sh", "-c", "python scripts/migrate.py && exec gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 2 --access-logfile - 'app:create_app()'"]
