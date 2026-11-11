FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY tutordesk_app ./tutordesk_app
COPY scripts ./scripts
COPY db/migrations ./db/migrations
ENV PORT=5000
EXPOSE 5000
# Migrates the database and creates the first manager (if configured) before serving.
CMD ["sh", "scripts/render_start.sh"]
