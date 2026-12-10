# AgentChaos API. The dashboard is deployed separately (see docs/deploy.md).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md constraints.txt ./
COPY agentchaos ./agentchaos
COPY demo ./demo
# constraints.txt pins every dependency, so a rebuild next month installs the
# same versions that were tested.
RUN pip install -c constraints.txt ".[postgres]"

# Run as an unprivileged user, from a directory the app can write a SQLite file to
# when no Postgres URL is configured.
RUN useradd --create-home appuser
USER appuser
WORKDIR /home/appuser

# Hosts such as Render set PORT; 8080 is the fallback for a local `docker run`.
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn agentchaos.api.main:create_app --factory --host 0.0.0.0 --port ${PORT:-8080}"]
