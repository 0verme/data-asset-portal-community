# Ephemeral CI fixture only. No database, application source, token or service in the image.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
COPY backend/requirements.txt /tmp/core.txt
COPY adapters/mcp/requirements.txt /tmp/adapter.txt
RUN python -m venv /opt/adapter && /opt/adapter/bin/pip install --no-cache-dir -r /tmp/adapter.txt && pip install --no-cache-dir -r /tmp/core.txt -r /tmp/adapter.txt
ENV MCP_TEST_PYTHON=/opt/adapter/bin/python PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
