FROM python:3.12-slim

# Install FFmpeg, Node.js (yt-dlp JS deciphering), and libfontconfig1 (PhantomJS runtime dependency)
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg nodejs libfontconfig1 && \
    rm -rf /var/lib/apt/lists/*

# Copy multi-arch PhantomJS 2.1.1 binary (native arm64 + native amd64)
# Wrap with OPENSSL_CONF=/dev/null so its OpenSSL 1.0 build runs cleanly on Debian 12
COPY --from=99designs/phantomjs:2.1.1 /usr/local/bin/phantomjs /usr/local/share/phantomjs/phantomjs
RUN printf '#!/bin/sh\nOPENSSL_CONF=/dev/null exec /usr/local/share/phantomjs/phantomjs "$@"\n' > /usr/local/bin/phantomjs && \
    chmod +x /usr/local/bin/phantomjs

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/data/cache

EXPOSE 8445

CMD ["python", "app.py"]