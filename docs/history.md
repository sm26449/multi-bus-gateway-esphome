# History, rollback and backup

Everything that changes is recorded. **Nothing is rewritten.**
- **Events** are append-only JSON Lines, one file per month: `data/history/2026-10.jsonl`.
- **What an event keeps** goes to content-addressed **blobs**: a YAML, a spec, a build log, a profile. They live in
  `data/blobs/<sha256>`, stored once, gzipped.
- **App images of good builds** are kept for rollback in `data/firmware/<configuration>/<build identity>.bin`.

Code: `app/history.py`.

## An event

```json
{"id":"a1b2c3d4e5f6","at":1791660000.123,"by":"admin","role":"admin","kind":"config.saved",
 "subject":"boiler-room","spec":"<sha256>","yaml":"<sha256>","previous_yaml":"<sha256>",
 "diff":{"added":2,"removed":2},"mac":"aabbccddee01","board":"lilygo_t_relay_esp32"}
```

- `by` is the user, or `node` for what a node did.
- `subject` is a node's MAC, a configuration, a `<configuration>.yaml` (builds) or a profile id.
- The shape stays close to the gateway's `audit.jsonl`, so both read alike.

| Kind | When | Its own fields |
|---|---|---|
| `config.advanced` | edits made outside the wizard were kept: the configuration is advanced (ESPHome Builder's) | `yaml`, `previous_yaml` (blobs), `diff` |
| `config.saved` | the wizard saved a configuration, a version was restored, or the service wrote a managed one again before its build because the generator changed (by `service`, `regenerated`) | `spec`, `yaml`, `previous_yaml` (blobs), `diff`, `replaced` (`edited` / `foreign`), `restored_from`, `regenerated` |
| `config.retired` | a configuration was retired (its YAML archived on the dashboard) | `yaml` (blob) |
| `build.finished` | a build ended | `status`, `step` (validate / compile), `error`, `identity`, `esphome`, `started`, `ended`, `log` (blob), `firmware_kept` (bytes) |
| `deploy.sent` | an update was sent to a node | `configuration`, `identity`, `size`, `md5`, `transport`, `rollback`, `command_id` |
| `deploy.result` | the node's answer: `done` (its new build announced itself), `failed` / `refused` | `status`, `build`, `detail`, `command_id` |
| `node.command` | a command sent (restart, factory reset, onewire scan, an entity set), or a node's answer to one | `action`, `entity`, `value`, `answer`, `status`, `detail`, `bulk` |
| `node.status` | online / offline (the node's will) | `status` |
| `node.announced` | a node first seen, or its IP / image / build / ESPHome changed | `first`, `chip`, `image`, `ip`, `build`, or `changed: {field: [before, after]}` |
| `node.label`, `node.forgotten` | a node's name in the list, site or tags changed, or the node forgotten | `label`, `site`, `tags`, `previous` / `name`, `ip` |
| `preset.saved`, `preset.deleted` | an IO preset of the user's saved (or imported) or deleted | `name`, `io` |
| `profile.saved`, `profile.deleted` | a board profile of the user's saved, imported or deleted | `how`, `profile`, `previous` (blobs), `overrides` |
| `auth.sensitive` | the node page login read, a firmware or a backup downloaded | `what` |
| `node.restarted` | a node started again on its own (power, a crash, a watchdog), seen from its announcement | `reset`, `boots`, `uptime_before` |
| `node.alert` | an alert about a node, sent to the notification service or not ([health-and-alerts.md](health-and-alerts.md)) | `alert`, `sent`, `detail`, `node`, `minutes` / `times` / `reset` |
| `node.log_level` | someone raised (or lowered) a node's log level | `level`, `minutes` |
| `rollout.finished` | a staged update ended: done, stopped at a failure, or cancelled | `status`, `reason`, `count` (per status), `nodes` (`mac`, `status`, `detail`) |
| `mbg.sent` | a node sent to MBG: its template, and its device the first time ([mbg-integration.md](mbg-integration.md)) | `status` (created / updated), `device_id`, `template_id`, `registers`, `forced` |

## Where it shows

| View | What |
|---|---|
| **Activity** (`#/activity`) | every event, newest first; filters by family, subject and user; *Older* pages back; buttons open what an event keeps |
| **Node → History** | the node's last 100 events (its subject is its MAC) |
| **Node → Firmware → Builds** | the builds of its configuration; **Install this build** rolls it back, or forward |
| **Configuration → Versions and builds** | every saved version: diff with the current file, **Restore** (saved again as a new version); every build with its log |

**API** (README):
- `GET /nodes/api/history?kind=&subject=&by=&before=&limit=`;
- `GET …/history/blob/{sha}` (admin);
- `GET …/specs/{name}/versions`;
- `GET …/specs/{name}/diff?a=&b=` (admin);
- `POST …/specs/{name}/restore`;
- `POST …/nodes/{mac}/commands {action: update, build: <identity>}` (a rollback).

## Rollback

- **What is kept:** every successful build keeps its app image under the image's own **SHA-256** (`artifact` in its
  `build.finished`), with its **build identity** (the file, the node core, ESPHome, our components and the secrets it
  was built with) and the **chip** it is for. Two builds of the same identity are two images, each kept as it is.
  Images kept before 2026-10-12 are named by their identity and still install.
- **How long:** the last **five** per configuration, plus the image each node was last sent and the one it says it
  runs, however long ago that was: a running image is never pruned.
- **The chip is checked** as for any update: a build for another chip is refused.
- **Installing one** works like any update: the node downloads it from the token server and restarts, keeping its
  Wi-Fi.
- **A configuration's text** comes back by **Restore** on a version. Then build and update, or roll back to a kept
  build of that version directly.

## Retention

| What | Kept |
|---|---|
| events | for good: a fleet writes a few thousand lines a month. Old months can be moved out by hand |
| blobs | for good. Small, and shared between events |
| firmware | the last 5 per configuration, plus the image each node was last sent and the one it runs |
| a running build's log | in memory while it runs, then as a blob with its `build.finished` |

## Backup and restore

- **Download:** Activity → **Download a backup** (admin, recorded as `auth.sensitive`). It is one zip of:
  - the whole data folder: the node list, the configurations' specs, the user's board profiles, the history with its
    blobs and kept firmware, the build state, health. The lists and health are written first, and the history is read
    as one moment, so every file is whole;
  - under `compiler/`: the compiler's `secrets.yaml` (the OTA, node page, hotspot and broker passwords the images
    were built with) and every configuration file. An advanced configuration exists only there: its spec cannot
    re-render it.
  - When the compiler cannot be read, the zip says so in `compiler/NOT-INCLUDED.txt` (and the header
    `X-Backup-Incomplete`): make another once it is back.
- **The server:** the service's `data` volume and the compiler's `/config` volume belong in your own backups.
- **Restore:**
  1. Stop the service and the compiler.
  2. Unzip the backup's data into the service's data folder (everything but `compiler/`). Keep its ownership: uid
     10001.
  3. Copy `compiler/secrets.yaml` and the configuration files into the compiler's `/config`. Without that
     `secrets.yaml`, new passwords are made: the nodes still take updates, but the node page login and pushing from
     Device Builder change.
  4. Start the compiler, then the service. The next build of each configuration writes the node core again.
