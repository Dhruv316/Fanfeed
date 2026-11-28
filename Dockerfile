# FanFeed service image (x86_64). Render builds and runs this file.
# The Python version below must equal .python-version (tests/unit/test_docker_files.py checks it).
FROM python:3.13-slim

# uv from its official image, pinned to an exact version.
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /usr/local/bin/

# PYTHONUNBUFFERED: log lines appear at once. PYTHONDONTWRITEBYTECODE: the running container
# writes no .pyc files. UV_COMPILE_BYTECODE: compile once at build time instead, so startup on
# the very small Render CPU does not recompile every library. UV_PYTHON_DOWNLOADS=never: use the
# image's Python 3.13 and never download another one.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Layer 1: dependencies only. Rebuilt only when pyproject.toml, uv.lock or .python-version change.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project

# Layer 2: the project itself. Rebuilt on every source change, and fast.
COPY README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# Run as a non-root user. No secrets are baked in: configuration comes from environment variables.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
USER app

# Exec form, so SIGTERM from Docker and Render reaches the Python process directly.
CMD ["python", "-m", "fanfeed"]
