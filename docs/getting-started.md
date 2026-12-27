# First steps

From an ESP board in its box to its relays and sensors in the gateway. Words in **bold** are in the
[glossary](glossary.md).

## 1. What you need

- **An ESP board.** One with a profile under **Boards** (LilyGO T-Relay, KinCony KC868…) is the easiest: the wizard
  already knows what it wires. Any ESP32, S2, S3, C3, C6 or ESP8266 board works with a generic profile.
- **Chrome or Edge on a computer** with a USB port, for the first flash only. Firefox and Safari cannot reach a USB
  device from a page.
- **A USB cable that carries data**, not one for charging only. Some boards need an adapter (the T-Relay needs its
  T-U2T); its profile says so.
- **The Wi-Fi network** the board will live on: its name and password.

## 2. Add a node

**+ Add a node** (admin) takes the board from new to online, once, over USB:

1. **Connect** the board and press **Connect & identify**. The browser asks which serial port. If nothing appears:
   - try another cable;
   - hold the board's **BOOT** button while plugging it in.
2. **The chip is identified** and the matching **basic image** is offered (**Build it** first if it was never built). **Install over USB** writes it (a minute or two).
3. **Wi-Fi:** the installer asks for the network and its password and hands them to the board over the cable
   (**Improv**). Without a cable, the board opens a hotspot, **MBG node setup**, protected by a password (an admin reads it with **Node page login**, top right): join it from a phone and pick the
   network there.
4. **The node appears under Nodes by itself**, online, with its MAC and IP. From now on, nothing needs the cable.

## 3. Configure it

A node with the basic image only reports itself. **Configure** it to give it IO:

1. **Pick the board.** Its fixed IO (relays, inputs, LEDs) is filled in for you. On a generic board, add what you
   wired: **+ Add** a relay, an input, a 1-Wire bus, an analog input…
2. **Wire it right:** each row's **How to wire** says what goes where ([wiring.md](wiring.md)).
3. **Name each thing** the way you will look for it ("Pump C1", "Supply temperature"). The name becomes its MQTT topic.
4. **Read the right-hand side:**
   - errors stop the save, in words;
   - warnings do not (a relay on a boot pin, a range nobody has confirmed);
   - the YAML preview is what the node will run.
5. **Save, then Build** (a few minutes the first time), then **Update the node over the network**. The node downloads
   its new firmware itself and restarts, keeping its Wi-Fi.
6. **Optional: a meaning in MBG** for each reading (`supply_temp`…), so the gateway names it the same on every board
   ([mbg-integration.md](mbg-integration.md)).

**The fail-safe:** every output turns **off** when the node has not reached the broker for a minute (60 s by default,
set per configuration): after a broker outage, and also after a start without the broker. Until the broker is back it
keeps them off: an output switched on from the node's own page is off again within 5 s. A node that cannot be told
what to do does not keep a pump running.

## 4. The node page

Click a node in the list:

| Tab | What it shows |
|---|---|
| Overview | online or not, its board, IP, signal, firmware, the last answer it gave; its memory, restarts and signal over the last day |
| Entities | its relays, inputs and sensors, live. Switching a relay needs the **operator** role |
| Configuration | what it was configured with; **Edit in the wizard** |
| Firmware | whether it runs the latest build; **Build**, **Update the node**, older builds to go back to |
| Log | its warnings and errors as it writes them; **Info** or **Debug** for 10 minutes ([health-and-alerts.md](health-and-alerts.md)) |
| In MBG | the node in the gateway: send it, update it ([mbg-integration.md](mbg-integration.md)) |
| History | everything that happened to it |
| Actions | restart, factory reset, forget |

## 5. Updates and rollback

- **"Update available"** in the list means a newer build of its configuration exists: **Update** on its page, or
  select several nodes in the list and **Update** them together: one at a time, each back on its new build before the
  next, stopped at the first that fails ([staged updates](health-and-alerts.md#6-staged-updates)).
- **"Build needed"** means the configuration (or the node core, or ESPHome) changed since the last build: **Build**
  first.
- **Going back:** Firmware → **Install this build** on an older build. The last five good builds of each configuration
  are kept.
- **A configuration's versions:** the wizard keeps every save; **Restore** makes an older one current again
  ([history.md](history.md)).

## 6. When something is wrong

| Seen | Likely | Do |
|---|---|---|
| the node is **offline** | no power, out of Wi-Fi range, or the broker is unreachable | check its power and signal; its outputs are off by the fail-safe |
| a relay does not switch | your role is viewer, or the node is offline | ask an admin for the operator role |
| a build fails | an error in the configuration that the wizard could not foresee | read the log under Build; **Try it** on the board, or ask with the log |
| the node does not come back after an update | the new firmware does not start | power it off and on; install an older build over USB |
| ESPHome **unreachable** (top right) | the compiler container is down | an admin restarts it ([operations.md](operations.md)) |

**Help on every page:** the **?** at the top right opens the part of these docs that page is about.
