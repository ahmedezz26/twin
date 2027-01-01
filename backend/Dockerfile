# The twin's backend as a container: the FastAPI app served by uvicorn on port 8000.
# The same image runs on a laptop, in CI and on AWS Lambda (terraform/streaming.tf).
# Build from the repo root: docker build -t twin-backend backend

# uv, only to install the dependencies. Images are pinned by version and digest, like the GitHub Actions.
FROM ghcr.io/astral-sh/uv:0.12.19@sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424 AS uv

# ---- Stage 1: build. Installs the locked dependencies into a virtual environment.
FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS build
COPY --from=uv /uv /bin/uv

# Compile to bytecode now (faster start), copy files out of uv's cache (it's a separate mount),
# skip the dev group, and use this image's Python instead of downloading one
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1 UV_PYTHON_DOWNLOADS=0

WORKDIR /app/backend
# Only pyproject.toml and uv.lock are needed here, so editing the code doesn't redo this slow step.
# The cache mount keeps downloaded packages between builds without putting them in the image.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project

# ---- Stage 2: runtime. Python, the installed dependencies and the app; no uv, no cache.
FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS runtime

# Run as an unprivileged user, never root
RUN groupadd --system --gid 999 twin \
 && useradd --system --gid twin --uid 999 --no-create-home twin

# Same layout as the repo, so config.py finds memory/ and knowledge/ next to backend/ (in /app)
WORKDIR /app/backend
COPY --from=build /app/backend/.venv .venv
COPY data ./data
COPY *.py ./
# The only folders the app may write to; the code and the libraries stay read-only (owned by root)
RUN mkdir /app/memory /app/knowledge && chown twin:twin /app/memory /app/knowledge

# Lambda Web Adapter: turns Lambda's events into normal web requests for uvicorn.
# Only Lambda starts programs in /opt/extensions, so everywhere else this file just sits there, unused.
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0@sha256:17cfd08eff1dfea3f6a9a1e9c65fdac80aa4919b6085e746615530f43f57d2f1 /lambda-adapter /opt/extensions/lambda-adapter
# Where the adapter finds the app, and how it knows the app is ready for the first question
ENV AWS_LWA_PORT=8000 AWS_LWA_READINESS_CHECK_PATH=/health

ENV PATH="/app/backend/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER twin
EXPOSE 8000
# 0.0.0.0 = listen on the container's network interface, not only its own loopback, so a published port reaches it
# --no-proxy-headers: otherwise the log has the visitor's IP address, which API Gateway sends along in a header.
# It is personal data and nothing here needs it. Now each line starts with the adapter's own address.
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
