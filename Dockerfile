FROM python:3.12-slim AS runtime

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY client.py core.py server.py auth_verifier.py instructions.json ./
COPY tools/ ./tools/
COPY schemas/ ./schemas/
COPY workflows/ ./workflows/

# Streamable-http transport. Override via env at runtime.
ENV MCP_HOST=0.0.0.0 \
    MCP_PORT=8000
EXPOSE 8000

CMD ["python", "server.py"]

# Test image: the runtime image plus pytest and tests/. CI builds it with
# `--target test` and runs it offline; it is never pushed.
FROM runtime AS test
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
# README.md: the directory-listing budget test counts it.
COPY pytest.ini README.md ./
COPY tests/ ./tests/
CMD ["python", "-m", "pytest"]

# Keep this last: a plain `docker build .` (no --target) builds the runtime image,
# never the test one.
FROM runtime
