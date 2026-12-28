# yt-dlp needs a JavaScript runtime for YouTube's challenges (https://github.com/yt-dlp/yt-dlp/wiki/EJS).
FROM denoland/deno:bin-2.9.10 AS deno

FROM python:3.14-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deno /deno /usr/local/bin/deno

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# Mount points, so that the image also works without docker-compose.yml.
RUN mkdir -p library cache db && chown 1000:1000 library cache db

# The user has no home folder; Deno and yt-dlp keep their caches here.
ENV HOME=/tmp DENO_DIR=/tmp/deno XDG_CACHE_HOME=/tmp/cache

USER 1000:1000

# The app reads proxy headers itself, and only from TRUSTED_PROXIES (app/client_address.py).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
