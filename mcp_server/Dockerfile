FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OP_RELAY_HOST=mcp.openpainter.dev
COPY mcp_server/requirements.txt .
RUN pip install --only-binary=:all: --no-cache-dir -r requirements.txt
COPY mcp_server/__init__.py mcp_server/server.py mcp_server/tools.json mcp_server/prompts.json mcp_server/index.html mcp_server/
COPY LICENSE .
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "mcp_server.server"]
