# The login: a reverse proxy in front

**This service has no login of its own, and no page of it may be published without a proxy that asks the gateway.**
It believes two request headers, `X-Mbg-User` and `X-Mbg-Role`, when the request also carries the secret it shares with
the proxy (`PROXY_SECRET`, sent as `X-Mbg-Proxy-Secret`). `docker-compose.yml` does not publish 8090 and does not start
without the secret.

There is no safe way to run it on a port of its own, without a proxy. If you have none, use the `proxy` profile below.

## What happens on each request

1. The browser asks for `https://gateway.example.com/nodes/`.
2. The proxy first asks the gateway, `GET http://multi-bus-gateway:8080/api/auth/forward`, with the browser's cookies.
3. The gateway answers **200** with `X-Mbg-User` and `X-Mbg-Role` for a live session, **302** to its login page for a
   browser without one, **401** for anything else without one.
4. On 200 the proxy puts those two headers on the request, **in place of** any the browser sent, adds
   `X-Mbg-Proxy-Secret`, and passes it to `http://mbg-esphome:8090`. On any other answer it returns that answer, and this
   service sees nothing.
5. This service compares the secret, in constant time, before it reads the role. Missing or wrong: **401**.

**The gateway's login must be on.** With it off, the gateway answers 200 and `admin` to everyone, and `/nodes` is open.

## You have no proxy: the `proxy` profile

It runs Traefik with the files in [examples/traefik/](../examples/traefik/), serving the gateway at `/` and this service
at `/nodes` on one HTTPS address. In `.env`:

```sh
COMPOSE_PROFILES=proxy
GATEWAY_HOST=gateway.example.com     # the name you open; it must resolve to this machine
```

- **Before Traefik starts,** `login-check` asks the gateway as a visitor without a session. If it is let in, the login is
  off and Traefik is not started. It checks at each `docker compose up`, not afterwards: do not turn the login off later.
- **The certificate** is self-signed until you give one: every browser warns. For your own, see
  `examples/traefik/dynamic/tls.yml.example`.
- **The gateway's own port** (8080, plain HTTP) stays as you published it. Use the HTTPS address from now on; you can
  close the other in the gateway's compose file.
- **The link on the gateway's Devices page:** set `ui.nodes_url` to `/nodes/` in the gateway's configuration.

## You have Traefik

Take [examples/traefik/dynamic/nodes.yml](../examples/traefik/dynamic/nodes.yml): the `mbg-nodes` router, the
`mbg-login` middleware and the `mbg-esphome` service, with your names in place of the `{{ env … }}` parts. Traefik must
be on the gateway's docker network. **`authResponseHeaders` is what makes it safe:** Traefik then replaces the two
headers with the gateway's. **`mbg-proxy-secret`** adds the secret: give Traefik's container the service's `PROXY_SECRET`,
and keep that middleware off every other router, or another service would be told the secret.

## You have Caddy

Take [examples/caddy/Caddyfile](../examples/caddy/Caddyfile). It drops the two headers from the request, then copies them
from the gateway's answer. Give Caddy's container the service's `PROXY_SECRET` as an environment variable.

## Another proxy

It will do if it can do **all** of this, for every path under `/nodes`:

- ask `/api/auth/forward` before each request, with the browser's `Cookie` and `Accept`, and with `X-Forwarded-Host` and
  `X-Forwarded-Proto` set by the proxy itself (the login redirect is made from them);
- pass the request on only after a 2xx answer, and return any other answer, redirects included, to the browser;
- **set `X-Mbg-User` and `X-Mbg-Role` from that answer, and never let the browser's own through;**
- set `X-Mbg-Proxy-Secret` to the service's `PROXY_SECRET`, towards this service only;
- keep the same host name as the gateway, or the session cookie is not sent;
- serve HTTPS (browsers allow Web Serial only there) and not buffer Server-Sent Events (`/nodes/api/stream`).

Only the Traefik and Caddy files were tested.

## Check it

From another machine, with `-k` while the certificate is self-signed:

```sh
U=https://gateway.example.com
curl -sk -o /dev/null -w '%{http_code}\n' $U/nodes/api/nodes                                   # 401: no session
curl -sk -o /dev/null -w '%{http_code}\n' -H 'X-Mbg-Role: admin' -H 'X-Mbg-User: x' $U/nodes/api/nodes   # 401 too
curl -s -m 5 http://gateway.example.com:8090/nodes/ ; echo "exit $?"                           # no answer: not published
```

Then log in as a **viewer** and send a forged `X-Mbg-Role: admin` to `/nodes/api/whoami` with that session's cookie: the
answer must still say `viewer`.

If any of these fails, stop the proxy before anything else.

From a container on the gateway's network, a forged login must be refused too:

```sh
docker run --rm --network "$(sed -n 's/^MBG_NETWORK=//p' .env)" curlimages/curl -s -o /dev/null -w '%{http_code}\n' \
  -H 'X-Mbg-Role: admin' -H 'X-Mbg-User: x' http://mbg-esphome:8090/nodes/api/nodes              # 401
```

## An installation from before the secret

Without `PROXY_SECRET` the service works as before and says so: a line in its log, `warnings` in `/nodes/api/health`, and a
banner on the page for an administrator. To close it, in this order (the other way round every page answers 401 until
the proxy has the secret):

1. Make one: `openssl rand -hex 32`.
2. Give it to the proxy, with the middleware or line from the examples, and reload the proxy. The service ignores it.
3. Set the same `PROXY_SECRET` for the service and recreate it. The banner goes away.

With this repository's `docker-compose.yml`, put `PROXY_SECRET` in `.env` and run `docker compose up -d`: both get it.

To change it, do the same with a new value; the page is away between the two restarts.

## What this does not protect

Whoever can read the proxy's or this service's environment (root on the host, or access to the Docker socket) has the
secret. A container that answers in the gateway's or this service's place on that network is not stopped by it either:
keep that network to containers you need ([security.md](security.md), G10).
