# Kestrel's container image (chapter 24). Cloud Build builds it from this file in chapter 25;
# with Docker installed you can build and run it yourself:
#   docker build -t kestrel . && docker run -p 8080:8080 --env-file .env kestrel
#
# No secret is ever written here: keys arrive as environment variables when the container starts.

FROM python:3.12-slim

# uv, pinned to one version, copied from its official image.
COPY --from=ghcr.io/astral-sh/uv:0.11.21 /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Dependencies first, on their own layer: they change less often than the code,
# so a code-only change rebuilds in seconds.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY kestrel ./kestrel
RUN uv sync --frozen --no-dev

# Build the search index and download both models now, so a new container answers
# its first question without a download (and works if the model hub is down).
ENV KESTREL_EMBEDDER=fastembed \
    KESTREL_RETRIEVER=rerank \
    KESTREL_INDEX_DIR=/app/var/index \
    FASTEMBED_CACHE_PATH=/app/.fastembed
RUN uv run --no-sync kestrel index \
 && uv run --no-sync python -c "from kestrel.knowledge.rerank import CrossEncoderReranker; CrossEncoderReranker().score('tent', ['a tent'])"

# Run as an ordinary user, not root: a bug in the app then can't change the image's files.
RUN useradd --uid 10001 --create-home kestrel \
 && mkdir -p /app/var \
 && chown -R kestrel /app/var /app/.fastembed
USER kestrel

# Production settings, and no downloads at run time: the models are already here.
ENV KESTREL_ENV=production \
    HF_HUB_OFFLINE=1
EXPOSE 8080
# Start the program straight from the image's environment: uv isn't needed once it's built
# (and `uv run` wants a writable cache, which the first real deploy didn't have).
# The port comes from $PORT (Cloud Run sets it; kestrel serve defaults to 8080).
CMD ["/app/.venv/bin/kestrel", "serve", "--host", "0.0.0.0"]
