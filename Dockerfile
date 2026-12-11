FROM public.ecr.aws/docker/library/node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
ENV NEXT_TELEMETRY_DISABLED=1 \
    BACKEND_API_URL=http://127.0.0.1:8000
RUN npm run build && npm prune --omit=dev

FROM public.ecr.aws/docker/library/python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=frontend /app/frontend /app/frontend
COPY backend/ backend/
COPY prompts/ prompts/
COPY start-railway.sh ./
ENV STORAGE_PATH=/data/sessions \
    NEXT_TELEMETRY_DISABLED=1
CMD ["bash", "/app/start-railway.sh"]
