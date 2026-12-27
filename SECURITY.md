# Security policy

This service builds firmware, keeps the passwords baked into it, and can command every node. Please report problems
privately.

## Supported versions

The latest release, and `main`.

## Reporting a vulnerability

**Not in a public issue.** Either:
- a private [security advisory](https://github.com/sm26449/multi-bus-gateway-esphome/security/advisories/new), or
- an e-mail to **stefan@multibus.dev** with `SECURITY` in the subject.

Say which version or commit, how to reproduce it, and what it gives an attacker; above all whether it works **without a
login**. Leave out real passwords, addresses and node identifiers.

## Read before reporting

- **The login is the gateway's.** The service trusts two headers a reverse proxy sets, and never publishes its port. A
  way around that with the shipped configuration is a vulnerability. Publishing port 8090, running with
  `AUTH_MODE=none`, or turning the gateway's login off is a misconfiguration the documentation warns against.
- **Known gaps** are listed, with their risk, in [docs/security.md](docs/security.md#known-gaps): shared node secrets,
  plain HTTP and MQTT on the LAN, unsigned updates, containers on the same docker network where `PROXY_SECRET` is not set.
- **A board in hand gives up its secrets.** By design they are only the nodes' own.
- **Not for the internet.** It is made for a trusted LAN or a VPN.
