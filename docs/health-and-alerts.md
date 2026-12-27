# Health, alerts and logs

What the service watches on every node, what it tells you, and the node's own log.

## 1. What a node reports

Every announcement (each minute; [mqtt-contract.md](mqtt-contract.md#announce)) carries, from cores of 2026-10-11 on:

| Field | Means |
|---|---|
| `heap` | free memory now, in bytes |
| `heap_min` | the lowest free memory since it started (ESP32) |
| `reset` | why it last started: `power_on`, `external` (its reset pin), `software` (a restart or an update), `panic` (a crash), `watchdog` (it hung), `brownout` (its supply dipped), `deep_sleep`, `unknown`. On an ESP8266, its own words (`Power on`, `Software/System restart`, `Exception`…) |
| `boots` | how many times it has started, kept across restarts. Counted as soon as it runs, before it reaches the broker (cores from 2026-10-12); kept in flash a minute later, so a node that restarts sooner is not counted. **An ESP8266 keeps it in RTC memory:** a power cut sets it back to 0, and a counter that went back is a restart too |
| `uptime` | seconds since it started, in 64 bits (cores from 2026-10-12): older cores wrap after 49.7 days, which is not taken for a restart |

A node on an older core has none of these: build and update it once.

## 2. What the service keeps

Per node, in `data/health.json`:
- **a sample every 10 minutes** of its Wi-Fi signal and free memory, for the last day (by time: a node offline for
  a week shows none, not the samples of a week ago);
- **its restarts:** when, and why, the last 20 (also in the history as `node.restarted`);
- **when it went offline**, for the last day: every time, however short (its will, read when it comes, not at the
  next 10-second tick);
- **when its outage started:** when it went offline (its will, or silence seen by a tick), not its last announcement.
  It is kept across a restart of the service.

**The node page** shows them under **Overview**: a line each for the signal and the free memory, its restarts with
their reasons, and the alerts sent.

## 3. Alerts

The service can send an alert to a **notification service** of yours, which delivers it (e-mail, a chat…). Only nodes with a **configuration** are alerted on; a node with the basic image is being set up.

| Type | When | Repeats |
|---|---|---|
| `mbg_node_offline` | a node offline for 5 minutes (`ALERT_OFFLINE_S`), counted from when it went offline | once, until it is back |
| `mbg_node_online` | that node back | after an offline alert only |
| `mbg_node_flapping` | offline 3 times within 30 minutes | at most hourly |
| `mbg_node_crashed` | a restart after a `panic`, a `watchdog` or a `brownout` | at most every 30 minutes |
| `mbg_node_restarting` | 3 restarts within 30 minutes, whatever the reason | at most hourly |

**Every alert's context:** `node` (the display name), `mac`, `ip`, `image`, plus `minutes`
(offline, online), `times` (flapping), `reset` and `restarts` (crashed, restarting).

**Each alert is in the history** (`node.alert`), with whether it was taken. **An alert that was not taken**
(unreachable, an error) does not count as sent: it is tried again after 5 minutes while it still holds, and
`mbg_node_online` follows only an offline alert that was delivered. **Without a notification service** this service sends
nothing, and the page still shows everything.

### Setting it up

Set `ALERTD_URL` and `ALERTD_API_KEY`. The service then sends, for each alert:

```
POST <ALERTD_URL>/v1/fire
X-API-Key: <ALERTD_API_KEY>
Content-Type: application/json

{"type": "mbg_node_offline", "context": {"node": "Boiler room", "mac": "aabbccddee01", …}, "source": "mbg-esphome"}
```

The names come from alertd, the service this was written for. It is not part of this project: anything that takes this
request will do, for example a small Node-RED flow or a script that turns it into a message. Any 2xx answer means
taken; a `status` in its JSON is kept in the history.

Suggested texts:

| Type | Severity | Title | Message |
|---|---|---|---|
| `mbg_node_offline` | warning | `{node} offline` | `{node} ({ip}) has been offline for {minutes} min. Its outputs go off by its fail-safe, unless that is off in its configuration.` |
| `mbg_node_online` | info | `{node} back` | `{node} is online again after {minutes} min.` |
| `mbg_node_flapping` | warning | `{node} keeps dropping off` | `{node} went offline {times} times in {minutes} min: check its power and Wi-Fi.` |
| `mbg_node_crashed` | critical | `{node} restarted: {reset}` | `{node} restarted after a {reset}. Look at its log on its page.` |
| `mbg_node_restarting` | critical | `{node} keeps restarting` | `{node} restarted {restarts} times in 30 min (last: {reset}).` |

**The fail-safe** turns a node's outputs off once it has been without the broker for its `failsafe_s` (60 s by
default), long before the offline alert, and keeps them off (every 5 s) until the broker is back; it is armed at
start too, for a node that never reaches the broker ([node-spec.md](node-spec.md)). A configuration may turn it off
(`failsafe_s: 0`): the alert says a node is gone, not whether its outputs are off.

## 4. The node's log

A configured node publishes its log on `mbg/nodes/<mac>/log` (the basic image has none: it does not know its MAC when
it is built).

- **Warnings and errors** by default: a healthy node is quiet.
- **More, for a while:** the node page's **Log** tab → **Info** or **Debug** for 10 minutes (operator). The node goes
  back to warnings by itself; a restart does too.
- **The service keeps the last 300 lines** per node, in memory only: they are gone after the service restarts. The page
  shows new lines as they come.
- **The broker account** of the nodes may write this topic (Mosquitto ACL: `write mbg/nodes/+/log`).

## 5. API

| Route | Role | What it does |
|---|---|---|
| `GET nodes/{mac}/health` | viewer | samples `[at, rssi, heap]`, restarts `[at, reason]`, offline times, the alerts sent, `alerts_configured` |
| `GET nodes/{mac}/log` | viewer | the last log lines `{at, level, line}` |
| `GET nodes/{mac}/log/stream` | viewer | the node's live log lines, Server-Sent Events `log`; the Log tab opens it while it is shown (the page's main stream carries no log lines) |
| `POST nodes/{mac}/log-level` `{level, minutes}` | operator | `warn` / `info` / `debug` for 1–60 minutes (default 10); 409 for a core without it |
| `GET status` | viewer | `alerts`: whether a notification service is set up, how many were sent, the last error |
| `POST nodes/commands` `{action: "update", macs}` | admin | starts a staged update (below); `restart` still goes to every node at once |
| `GET rollouts/current` | viewer | the running staged update, or the last one: each node's status and why |
| `POST rollouts/current/cancel` | admin | stop after the node being updated now |

## 6. Staged updates

Updating several nodes at once (select them in the list → **Update**) is a **rollout**:
- **One node at a time.** Each must come back **running its new build** before the next one starts. The first is the
  canary, and so is every one after it.
- **The first that fails stops it:** an update refused or failed by the node, or a node that does not come back
  within 7 minutes. The nodes after it keep what they run.
- **Skipped, without stopping:** a node offline when its turn comes, one already up to date, one with nothing newer to
  install (its state is unknown, or its configuration changed and was not built), one already being updated, one
  whose configuration has no build yet. Updating those would install what it may already run, and could never be
  confirmed.
- **Done** means seen online and running exactly the build it was sent: its announced `build_id` is that build's
  identity. A core from before 2026-10-12 (no `build_id`) counts when it runs the image sent, built no earlier than
  that build ([mqtt-contract.md](mqtt-contract.md#event)).
- **Stop after the current node:** the list shows the rollout while it runs (and for 15 minutes after), with
  **Stop after the current node** for an admin.
- **Recorded:** each node's update as usual (`deploy.sent`, `deploy.result`), and the rollout's outcome as
  `rollout.finished`. A rollout running when the service stops ends as `stopped`, the nodes after it not started.

