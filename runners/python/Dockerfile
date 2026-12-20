FROM python:3.12-slim
RUN useradd -m -u 10001 bot && apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
USER bot
WORKDIR /bot
