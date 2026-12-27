# multi-bus-gateway-esphome — the compiler (docs/adr/0008-own-compiler.md).
# The ESPHome version IS this tag: upgrading ESPHome is changing it, rebuilding,
# rebuilding every image (their build identity changes with it).
# digest-pinned: a re-pushed tag never changes what compiles
FROM ghcr.io/esphome/esphome:2026.12.2@sha256:fdb7390acb8882e11648b96b1fb40c0dff3955ae49ff3c589e111bec717ca122
COPY server.py entrypoint.sh smoke_test.py /srv/
ENTRYPOINT ["/srv/entrypoint.sh"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:6052/health', timeout=4)" || exit 1
