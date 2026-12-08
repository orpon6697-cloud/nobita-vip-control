# NOBITA VIP ULTRA - web control center (Render / Oracle VPS / any Docker host)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0

WORKDIR /app

RUN pip install --no-cache-dir \
        "aiohttp>=3.9" "httpx>=0.25" "requests>=2.31" "pycryptodome>=3.20" \
        "protobuf>=5.27,<8" "protobuf-decoder>=0.2" "colorama>=0.4.6" \
        "google-play-scraper>=1.2.4" "urllib3>=2.0"

COPY . .

EXPOSE 10000
CMD ["python3", "webapp.py"]
