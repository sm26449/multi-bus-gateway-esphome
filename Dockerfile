# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway
# digest-pinned (docs/dependencies.md says how to refresh it); the tag is for humans
FROM python:3.11-slim@sha256:bab1b7ef4b450c81002278d035eff85ebe394ae94df904f7a3ba14f7e16e487b
LABEL org.opencontainers.image.licenses="AGPL-3.0-or-later"

# Debian's security fixes newer than the base image's last rebuild; the scan of a release refuses it without them
RUN apt-get update && apt-get dist-upgrade -y --no-install-recommends && apt-get clean && rm -rf /var/lib/apt/lists/*

RUN useradd --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin mbg
WORKDIR /srv
# the lock, not the ranges: a rebuild on another day installs what was tested
COPY requirements.lock .
RUN pip install --no-cache-dir --no-deps -r requirements.lock \
    # the service needs neither build tool, and the scan flags what they bring along
    && pip uninstall -y setuptools wheel
COPY app ./app
COPY static ./static
COPY firmware ./firmware
COPY boards ./boards
COPY presets ./presets
COPY docs ./docs
COPY LICENSE NOTICE THIRD-PARTY-LICENSES.txt ./
COPY LICENSES ./LICENSES
# a named volume takes this ownership on its first mount
RUN mkdir -p /data && chown mbg:mbg /data
VOLUME /data
USER mbg
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8090/nodes/api/health', timeout=4)" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090", "--proxy-headers", "--forwarded-allow-ips", "*"]
