# Contributing

Bug reports, board profiles, translations and code are welcome.

## Before a pull request

```sh
docker run --rm -v "$PWD":/srv -w /srv -e PYTHONDONTWRITEBYTECODE=1 python:3.11-slim sh -c \
  "pip install -q -r requirements-dev.txt && ruff check --no-cache . && python -m pytest -q -p no:cacheprovider --timeout=60"
```

- **A behaviour change comes with a test** that fails without it, and with its line in the documentation.
- **Commits** follow [Conventional Commits](https://www.conventionalcommits.org/): `fix(wizard): …`, `feat(boards): …`.
- **Interface texts** go through `t()` and get their Romanian in `static/lang/ro.json`; a test fails when one is missing
  ([docs/languages.md](docs/languages.md)).
- **Dependencies** are pinned; [docs/dependencies.md](docs/dependencies.md) says how to update each.
- **Nothing private** in code, tests, logs or screenshots: no passwords, real addresses, MACs or site names. Use
  `192.0.2.x`, `gateway.example.com` and `aabbccddeeff`.

## A board profile

The most useful contribution. [docs/board-profiles.md](docs/board-profiles.md) goes step by step from the maker's
schematic. Say in the pull request **what you checked on the board itself** and what comes only from its documents.
`scripts/validate_profiles.py` runs ESPHome's own validation on it (CI does too).

## Safety

A profile or a generator change can switch real relays, heaters and inverters. Outputs start off, sending on a bus is off
unless allowed, and a pin nobody verified is a warning, not a guess. Keep it so.

## Licence

By contributing you agree that your contribution is licensed under AGPL-3.0-or-later, like the project.
