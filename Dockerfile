# syntax=docker/dockerfile:1
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY config/ /app/config/
COPY demo/datasets/ /app/demo/datasets/
COPY deploy/compose/build-frontend.mjs ./
RUN --network=none node build-frontend.mjs

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS backend
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt \
    && groupadd --gid 10001 dap && useradd --uid 10001 --gid dap --no-create-home dap \
    && install -d -o dap -g dap /app/uploads
COPY backend/ backend/
COPY config/ config/
COPY demo/lineage_showcase.py demo/lineage_showcase.py
COPY deploy/compose/postgres-profile.yaml /etc/dap/database.yaml
COPY --chmod=755 deploy/compose/backend.sh /usr/local/bin/dap-backend
COPY --from=frontend-build /app/frontend/dist/build-info.json backend/build-info.json
USER dap
ENTRYPOINT ["dap-backend"]
CMD ["serve"]

FROM nginx:1.30-alpine@sha256:f0727776f9401cbf050049551a438f4a5343b007220b14c9432af54a0bb9a849 AS web
COPY deploy/compose/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=frontend-build /app/frontend/dist/ /usr/share/nginx/html/
