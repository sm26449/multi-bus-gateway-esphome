# 0002: Single sign-on through the gateway, with an absolute login redirect

- **Status:** accepted
- **Date:** 2026-10-10

## Context

The service needs a login. A second user database would mean a second password per person and a second place to
revoke access. The gateway already has users, roles (viewer, operator, admin), passkeys and sessions. Both live on the
same host name, so the browser sends the gateway's session cookie to `/nodes` too.

## Decision

- **Traefik checks the login.** A router for `/nodes` (`Host(gateway.example.com) && PathPrefix(/nodes)`, priority 100)
  uses a forwardAuth middleware `mbg-login` → `http://multi-bus-gateway:8080/api/auth/forward`, with
  `authResponseHeaders: [X-Mbg-User, X-Mbg-Role]`.
- **The gateway answers:**
  - 200 with the two headers for a live session;
  - for a browser without one, a 302 to the login page;
  - 401 for an API call;
  - admin when its auth is off.
- **The redirect is absolute,** `<X-Forwarded-Proto>://<X-Forwarded-Host>/`. Traefik resolves a relative `Location`
  against its own view of the auth address, so `/` sent browsers to `http://multi-bus-gateway:8080/`.
- **The service trusts the two headers** (since [0014](0014-proxy-secret.md), only with the proxy's secret). It publishes no
  port, so nothing outside the docker network can set them, and Traefik overwrites whatever the client sent. What
  remained, a container on that network, is what 0014 closes ([security.md](../security.md), G10).

## Consequences

- One login, one place to remove a user. Roles carry over unchanged.
- **Ports:** the app's port must never be published. A published port would let anyone send the headers.
  `AUTH_MODE=none` exists only for tests.
- **Every request costs one extra call to the gateway.** It is cheap: a session lookup.
- **Checked:** a forged `X-Mbg-Role` with a viewer session came out as viewer.
