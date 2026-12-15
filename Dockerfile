# List-In as an online web service (used by Render; works on any Docker host)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    LISTIN_SERVER=1 \
    LISTIN_NO_BROWSER=1 \
    LISTIN_DATA=/var/data/list-in

WORKDIR /app
COPY requirements.txt .
# Playwright's bundled Node needs libatomic1, which the slim image lacks
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt gunicorn==23.0.0 \
 && python -m playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

COPY . .
# Seed the demo profile (fictional broker) into the data folder on first start
RUN mkdir -p /var/data/list-in/profile && cp data/profile/profile.json /var/data/list-in/profile/

# Render sets $PORT. One worker (Chromium is memory hungry), a few threads,
# long timeout because making a brochure downloads and processes photos.
CMD gunicorn app:app --bind 0.0.0.0:${PORT:-10000} --workers 1 --threads 4 --timeout 300 --access-logfile -
