# API

What the page uses. A caller needs the gateway's login like the page does ([reverse-proxy.md](reverse-proxy.md)).

Everything lives under `/nodes/api` (OpenAPI at `/nodes/api/docs`).

| Route | Role | What it does |
|---|---|---|
| `GET status` | viewer | compiler reachable and version, MQTT connected, configuration problems |
| `GET families` | viewer | the chip families and the chips that cannot take the basic image |
| `GET boards` | viewer | the board profiles: a generic one per chip family, then real boards ([boards/README.md](../boards/README.md)) |
| `POST boards/preview` · `POST boards/try` | admin | a draft profile checked (errors, pin map); tried through ESPHome's own validation with the IO the wizard can generate on it |
| `GET esphome/names` | viewer | ESPHome's integration names (an id may not be one) |
| `GET specs` · `GET specs/{name}` | viewer | the wizard's configurations with their owner state (`managed` / `edited` / `advanced` / `foreign` / `missing` / `unknown`); one with its spec and file ([docs/node-spec.md](node-spec.md)) |
| `POST specs/new` · `POST specs/preview` | admin | a board's new spec (its fixed IO); a spec's errors, warnings and YAML, nothing saved |
| `PUT specs/{name}` `{spec, force?, create?}` | admin | check, render and write the configuration; an edited or advanced file needs `force`, a new one (`create`) never replaces another |
| `GET specs/{name}/edits` · `POST specs/{name}/keep` | viewer · admin | how the file differs from what the wizard wrote; keep the edits (advanced) |
| `GET boards/{id}` | viewer | one board: its profile and every GPIO (free / fixed / reserved / unusable) with capabilities and warnings |
| `GET node-login` | admin | the login of the nodes' own pages (`http://<ip>/`) |
| `GET nodes/{mac}` | viewer | one node: its configuration, firmware state (`up_to_date` / `update_available` / `build_needed` / `unknown`), history (newest first), live entity states, and its entities' keys and names (`entities`) |
| `POST nodes/{mac}/entities/{component}/{object_id}` `{command}` | **operator** | switch an entity: a switch `ON`/`OFF`/`TOGGLE`, a number, a select's option (a buzzer's pattern), a button's press (its mute). Logged in the node's history |
| `POST nodes/commands` `{action, macs}` | admin | restart several nodes, or update them as a staged update (one at a time, each back before the next, stopped at the first failure) |
| `GET rollouts/current` · `POST rollouts/current/cancel` | viewer · admin | the staged update's progress; stop it after the current node |
| `GET nodes/{mac}/health` · `GET nodes/{mac}/log` · `GET nodes/{mac}/log/stream` · `POST nodes/{mac}/log-level` | viewer · viewer · viewer · operator | health samples and restarts; the node's log, and its live lines (Server-Sent Events); more log for a while ([docs/health-and-alerts.md](health-and-alerts.md)) |
| `DELETE specs/{name}` | admin | retire a configuration: its YAML to the compiler's archive, the spec removed; the node keeps running |
| `GET stream` | viewer | Server-Sent Events: `hello` (every node), then `node`, `state`, `gone`; `resync` the moment a slow client lost some (it reloads); a keep-alive every 15 s. Log lines have their own stream |
| `GET history?kind=&subject=&by=&before=&limit=` | viewer | everything that happened, newest first ([docs/history.md](history.md)) |
| `GET history/blob/{sha}` | admin | what an event keeps: a YAML, a spec, a build log, a profile |
| `GET specs/{name}/versions` · `GET specs/{name}/diff?a=&b=` · `POST specs/{name}/restore` | viewer · admin · admin | a configuration's versions and builds, a diff, restoring a version |
| `PUT boards/{id}` · `POST boards/import` · `DELETE boards/{id}` · `GET boards/{id}/export` | admin · admin · admin · viewer | the user's board profiles, kept on the service's volume |
| `GET backup` | admin | everything this service keeps, as one zip |
| `GET nodes` | viewer | the announced nodes, with `online` |
| `GET nodes/{mac}/mbg` · `POST nodes/{mac}/mbg` `{force?}` | viewer · admin | the node in the gateway: its template and device; send it ([docs/mbg-integration.md](mbg-integration.md)) |
| `GET mbg` · `GET mbg/fields` | viewer | whether nodes can be sent; MBG's canonical and user fields (a reading's meaning) |
| `GET configs` | viewer | the compiler's configurations (the basic images left out) |
| `POST bootstrap/{family}?flash=` | admin | write the basic image's YAML and the secrets; says whether a build is still needed |
| `POST builds` `{configuration}` | admin | start a build, or join the one already running |
| `GET builds/{id}?since=n` | admin | the build's status and log lines from *n* |
| `GET manifest/{config}` | admin | the esp-web-tools manifest (factory image at 0) |
| `GET firmware/{config}?file=` | admin | a built image |
| `POST nodes/{mac}/commands` `{action[, configuration]}` | admin | `restart`, `update` (the node pulls the image), `factory_reset` |
| `PATCH nodes/{mac}` `{label?, site?, tags?}` | admin | our name for a node, its site and tags |
| `GET presets` · `PUT presets/{id}` · `DELETE presets/{id}` · `GET presets/{id}/export` | viewer · admin · admin · viewer | IO presets ([docs/presets.md](presets.md)) |
| `DELETE nodes/{mac}` | admin | forget a node (clears its retained announcement) |
| `GET /nodes/docs/{path}` | viewer | the docs, for the help panel |
| `GET health` | — | for the container's healthcheck; `warnings` when `PROXY_SECRET` is not set |
| `GET whoami` | — | the user and role the service sees |

Update downloads are served on a separate port, `:8091`, which has a single route, `GET /ota/<token>.bin`, and no
login. See [docs/architecture.md](architecture.md).
