FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY server.py start.sh README.md /app/
COPY static /app/static

RUN mkdir -p /app/bin /app/data /app/downloads \
    && curl -fsSL https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp_linux -o /app/bin/yt-dlp \
    && chmod +x /app/bin/yt-dlp \
    && chmod -R a+rwx /app/bin /app/data /app/downloads

ENV NOCTIS_HOST=0.0.0.0

EXPOSE 8765

CMD ["sh", "-c", "python3 server.py --public --port ${PORT:-8765}"]
