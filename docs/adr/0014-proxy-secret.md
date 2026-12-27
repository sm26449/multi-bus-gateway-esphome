# 0014 — A secret shared by the reverse proxy and the service

Date: 2026-12-26. Status: accepted.

## Context

The service has no login: it believes `X-Mbg-User` and `X-Mbg-Role`, which the reverse proxy sets from the gateway's
answer ([0002](0002-sso-via-mbg-forwardauth.md)). Port 8090 is not published, but every container on the gateway's docker
network reaches it, and any of them could write those headers and be admin: read the secrets baked into firmware, build
and send images (G10 in [security.md](../security.md)).

## Decision

- **`PROXY_SECRET`**, one random value held by the proxy and the service. The proxy adds it to each request it passes to
  this service, as `X-Mbg-Proxy-Secret`, after the login check. The service compares it in constant time before it
  reads the role; missing or wrong is a 401.
- **To this service only:** in the Traefik example it is a middleware of the `/nodes` router, in the Caddy example a
  line of its `reverse_proxy`. The gateway and other services never receive it.
- **`docker-compose.yml` does not start without it.**
- **An installation without the setting works as before and says so:** a warning in the log, `warnings` in
  `/nodes/api/health` (which stays healthy: a container restarted for this would help nobody), and a banner on the page for
  an administrator. A viewer's page does not show it.
- **What stays open without it:** `/nodes/api/health` for the container's healthcheck, and the static files, which hold
  nothing private. The download server on 8091 is separate and has its own tokens.

## Alternatives

- **A network of the proxy and this service only:** the proxy must also reach the gateway, and the service the broker
  and the gateway, so the networks would have to be split on installations we do not control.
- **The service asks the gateway itself, with the cookie:** a second login check per request and a second place that
  must follow the gateway's session rules.
- **Mutual TLS:** certificates to make, mount and renew, for the same result on one host.

## Consequences

- Whoever can read either container's environment (root, the Docker socket) has the secret. It does not protect
  against that, nor against a container that takes the gateway's name on the network.
- A proxy without the secret gets 401 on every page: an existing installation gives it to the proxy first, then to the
  service ([reverse-proxy.md](../reverse-proxy.md#an-installation-from-before-the-secret)).
