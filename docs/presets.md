# Presets, clones, sites and tags

Tools for more than a few nodes.

## 1. IO presets

A preset is a named group of IO, added to a configuration in one go: "a pump circuit" is a relay and a 1-Wire bus for
its temperatures. In the wizard, under the IO list: **+ From a preset…**.

**What a preset carries:** each IO's kind, name, settings (pull-up, debounce, interlock group, scale, unit…) and its
meaning in MBG.

**What it never carries** (left out when a preset is saved or imported):
- **pins:** the wizard picks them when the preset is added;
- **1-Wire addresses:** they belong to one node's own sensors. Add them from what the node finds on its bus.

**Where each IO goes when added:**
**Before anything changes,** the wizard shows where each IO would go, and adds the preset only on **Add**.
1. **A terminal the board already wires for that kind, still unused,** is taken over first: one switched off (*use*
   unticked) first, then one still as the board named it, with no meaning and no interlock. On a KinCony with eight
   relays, "Pump" becomes relay 1 renamed, not a new relay.
2. **When the board has terminals of that kind and every one is in use,** the IO is left out: a relay on a bare GPIO
   of an expander board drives nothing.
3. Otherwise (a board without terminals of that kind) **a free pin that can do it**, the way **+ Add** picks one.
4. If there is none, the IO is left out, and a notice says which.

**Save as preset…** with the name of a preset that exists asks before replacing it.

Names are kept unique: a second "Pump" becomes "Pump 2". Check the result before saving; it is an ordinary
configuration from then on.

**Built-in presets** (in `presets/`):

| Preset | IO |
|---|---|
| Pump circuit | a relay "Pump", a 1-Wire bus "Circuit temperatures" |
| Door and window contacts | two inputs, pull-up, 50 ms debounce |
| Shutter (up / down) | two relays in one interlock group |
| Energy meter (S0 pulses) | a pulse counter read as kW (1000 imp/kWh) |

**Your own:** in the wizard, **Save as preset…**. Name it, say what it is for, and tick which IO. It is kept on the
service's volume (`data/presets/`), in the backup, and offered on every configuration. A preset is a JSON file:
- export it with `GET /nodes/api/presets/{id}/export`;
- import it with `PUT /nodes/api/presets/{id}`;
- a built-in preset's id cannot be taken.

## 2. Clone a configuration

**Configurations → Clone…** opens a copy of a configuration in the wizard for another node:
- the same board and IO;
- a new display name;
- the other node's MAC: a node without a configuration from the list, or typed.

**1-Wire sensors are left out** (they are the first node's own); everything else is kept, meanings included. Nothing
is saved until you save it. One node has one configuration, so a MAC that already has one is refused at save.

## 3. Sites and tags

On a node's page: **Actions → Name, site and tags…**:
- **Site:** where the node is ("Boiler room", "Garage"), one per node;
- **Tags:** words to find and act on several nodes at once ("heating", "pumps"), up to 12. Lower-case: letters,
  digits, spaces, `.`, `-`, `_`.

**In the node list:**
- a **Site** choice and a row of **tag chips** filter the list;
- the search finds sites and tags too;
- with a filter on, **select all** takes the nodes shown, so *Update* or *Restart* acts on one site or one tag.

They are this service's own: the node does not know them, and an announcement never changes them. Each change is in
the history (`node.label`).

## 4. API

| Route | Role | What it does |
|---|---|---|
| `GET presets` | viewer | every preset, built-in first (`source: builtin` or `custom`), and errors in the user's files |
| `PUT presets/{id}` | admin | save or import one of yours; a built-in id is refused |
| `DELETE presets/{id}` | admin | delete one of yours |
| `GET presets/{id}/export` | viewer | the preset as a file |
| `PATCH nodes/{mac}` `{label?, site?, tags?}` | admin | ours about a node; an empty value clears it |
