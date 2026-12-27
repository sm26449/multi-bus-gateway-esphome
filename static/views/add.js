// multi-bus-gateway-esphome — add a node: one flow from a board on this
// computer's USB port to a node on the network, ready to configure.
// Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
//
// 1 identify (esptool-js: chip, flash, MAC) → 2 the basic image for that chip
// (built already, usually) → 3 install + Wi-Fi (esp-web-tools, Improv) →
// 4 wait for that MAC to announce itself → 5 configure it.
import { ESPLoader, Transport } from '/nodes/static/vendor/esptool-js/bundle.js';
import { api, esc, followBuild } from '/nodes/static/common.js';
import { store, subscribe, can, displayName, fmtMac } from '/nodes/static/store.js';
import { t } from '/nodes/static/i18n.js';

// built when the view opens: the language is known by then
const template = () => `
  <h2>${esc(t('Add a node'))}</h2>
  <ol class="flow" id="flow">
    <li data-step="1"><b>${esc(t('Connect'))}</b><span>${esc(t('USB → identify'))}</span></li>
    <li data-step="2"><b>${esc(t('Image'))}</b><span>${esc(t('for its chip'))}</span></li>
    <li data-step="3"><b>${esc(t('Install'))}</b><span>${esc(t('and Wi-Fi'))}</span></li>
    <li data-step="4"><b>${esc(t('On the network'))}</b><span>${esc(t('it announces itself'))}</span></li>
    <li data-step="5"><b>${esc(t('Configure'))}</b><span>${esc(t('board and IO'))}</span></li>
  </ol>
  <section class="card" id="s1">
    <h3>${esc(t('1 · Connect the board to this computer'))}</h3>
    <p class="hint">${t("A USB <b>data</b> cable, Chrome or Edge. If nothing answers, hold the board's <b>BOOT</b> (IO0) button while connecting. A CH340 / CP210x board may need its driver on Windows. Boards without a USB chip (LilyGO T-Relay) need their USB-serial adapter.")}</p>
    <div id="serial-missing" class="banner warn" hidden>${esc(t('This browser cannot reach USB ports (Web Serial): use Chrome or Edge, over https.'))}</div>
    <div class="row"><button id="btn-identify" class="primary">${esc(t('Connect & identify'))}</button><span class="hint" id="identify-state"></span></div>
    <dl class="facts" id="chip-facts" hidden></dl>
    <div id="known"></div>
  </section>
  <section class="card" id="s2">
    <h3>${esc(t('2 · The basic image'))}</h3>
    <p class="hint">${esc(t('No Wi-Fi inside: you give it the network right after installing. It takes updates over the network and shows up in the list by itself; its IO comes later, over the air.'))}</p>
    <div class="row grid">
      <label>${esc(t('Chip'))}<select id="family"></select><span class="hint" id="family-hint">${esc(t('set by identify, or choose it'))}</span></label>
      <label id="flash-wrap" hidden>${esc(t('Flash (ESP8266)'))}<select id="flash"><option value="4MB">${esc(t('4 MB or more'))}</option><option value="1MB">1 MB</option></select></label>
    </div>
    <div class="row"><button id="btn-prepare">${esc(t('Build it'))}</button><span class="hint" id="prepare-state"></span></div>
    <pre class="log" id="build-log" hidden></pre>
    <details id="advanced"><summary>${esc(t('Advanced installs'))}</summary>
      <p class="hint">${esc(t('A configuration that is already on the ESPHome dashboard, or a firmware file of your own.'))}</p>
      <div class="row grid">
        <label>${esc(t('Configuration'))}<select id="config"></select></label>
        <button id="btn-config">${esc(t('Use it'))}</button>
      </div>
      <div class="row grid">
        <label>${esc(t('File (.bin)'))}<input type="file" id="file" accept=".bin"></label>
        <label>${esc(t('Write at'))}<input id="offset" value="0x0" size="8" spellcheck="false"><span class="hint">${esc(t('0x0 for a factory image'))}</span></label>
        <label class="check"><input type="checkbox" id="erase"> ${esc(t('erase all first'))}</label>
        <button id="btn-flash-file">${esc(t('Write the file'))}</button>
      </div>
      <progress id="flash-progress" max="100" value="0" hidden></progress><span class="hint" id="flash-state"></span>
    </details>
  </section>
  <section class="card" id="s3">
    <h3>${esc(t('3 · Install'))}</h3>
    <div id="install-slot"><p class="hint">${esc(t('Choose the chip first: the image is checked, and built if it has to be.'))}</p></div>
    <p class="hint">${t("After writing, the same dialog asks for the Wi-Fi (sent over the cable, never stored here). A phone can do it instead, through the board's hotspot <b lang='en'>MBG node setup</b> (its password: Node page login, top right).")}</p>
    <p class="hint">${esc(t('An ESP32-S2, S3, C3 or C6 board flashed through a USB-serial chip (CH340, CP210x) rather than the chip\'s own USB: the basic image talks on the chip\'s own USB, so the Wi-Fi over the cable may not reach it — use the hotspot. Its configuration, once made, talks on the cable.'))}</p>
  </section>
  <section class="card" id="s4">
    <h3>${esc(t('4 · On the network'))}</h3>
    <div id="waiting"><p class="hint">${esc(t('Waiting for the board to announce itself…'))}</p></div>
  </section>`;

export default async function addView(el) {
  if (!can('admin')) {
    el.innerHTML = `<div class="banner">${esc(t('Adding a node needs the admin role.'))}</div>`;
    return () => {};
  }
  el.innerHTML = template();
  const $ = id => el.querySelector('#' + id);
  const st = { families: [], unsupported: {}, detected: null, prepared: null, startedAt: Date.now() / 1000 };
  const step = n => el.querySelectorAll('#flow li').forEach(li => {
    li.classList.toggle('done', Number(li.dataset.step) < n);
    li.classList.toggle('on', Number(li.dataset.step) === n);
  });
  step(1);
  if (!('serial' in navigator)) $('serial-missing').hidden = false;

  const f = await api('/families');
  st.families = f.families;
  st.unsupported = f.unsupported;
  $('family').innerHTML = `<option value="">${esc(t('— choose —'))}</option>` + f.families.map(x => `<option value="${x.id}">${esc(x.label)}</option>`).join('');

  // ── 1 identify ────────────────────────────────────────────────────────────
  $('btn-identify').addEventListener('click', async () => {
    if (!('serial' in navigator)) return;
    let transport = null;
    try {
      const port = await navigator.serial.requestPort();
      $('identify-state').textContent = t('talking to the board…');
      transport = new Transport(port, true);
      const terminal = { clean() {}, writeLine() {}, write() {} };
      const loader = new ESPLoader({ transport, baudrate: 115200, terminal });
      const chipName = await loader.main();
      const chip = loader.chip;
      const facts = {
        Chip: await chip.getChipDescription(loader).catch(() => chipName),
        Features: (await chip.getChipFeatures(loader).catch(() => [])).join(', '),
        Crystal: `${await chip.getCrystalFreq(loader).catch(() => '?')} MHz`,
        MAC: await chip.readMac(loader).catch(() => '?'),
        Flash: (await loader.detectFlashSize().catch(() => undefined)) || t('unknown'),
      };
      const LABELS = { Chip: t('Chip'), Features: t('Features'), Crystal: t('Crystal'), MAC: 'MAC', Flash: t('Flash') };
      await loader.after('hard_reset').catch(() => {});
      const mac = String(facts.MAC).replace(/:/g, '').toLowerCase();
      st.detected = { ...facts, mac, name: chip.CHIP_NAME };
      $('chip-facts').hidden = false;
      $('chip-facts').innerHTML = Object.entries(facts).map(([k, v]) => `<dt>${esc(LABELS[k] || k)}</dt><dd>${esc(v)}</dd>`).join('');
      const fam = st.families.find(x => x.chip === String(chip.CHIP_NAME).toUpperCase());
      if (fam) {
        st.detected.family = fam.id;
        $('family').value = fam.id;
        $('family-hint').textContent = t('detected: {chip}', { chip: fam.label });
        // under 4 MB the 4 MB layout does not fit: the 1 MB one does (2 MB modules too)
        if (fam.id === 'esp8266') $('flash').value = /^(\d+)MB$/.test(facts.Flash) && parseInt(facts.Flash, 10) >= 4 ? '4MB' : '1MB';
      } else {
        const why = st.unsupported[String(chip.CHIP_NAME).toUpperCase()];
        $('family-hint').textContent = `${chip.CHIP_NAME}: ${why || t('no basic image for it')}`;
      }
      $('identify-state').textContent = t('identified — the port is free again');
      const known = store.nodes.get(mac);
      $('known').innerHTML = known ? `<div class="banner">${esc(t('This board is already a node:'))} <a href="#/node/${mac}">${esc(displayName(known))}</a>.
        ${esc(t('Installing again replaces its firmware.'))}</div>` : '';
      step(2);
      chipChanged();
      watch();
    } catch (e) {
      $('identify-state').textContent = e.name === 'NotFoundError' ? t('no port chosen') : t('could not talk to the board: {error}', { error: e.message });
    } finally {
      if (transport) await transport.disconnect().catch(() => {});
    }
  });

  // ── 2 the image ───────────────────────────────────────────────────────────
  let chipSeq = 0;
  async function chipChanged() {
    const fam = $('family').value;
    const mine = ++chipSeq;                       // the chip chosen last wins, whatever answers last
    $('flash-wrap').hidden = fam !== 'esp8266';
    st.prepared = null;
    installSlot();
    try {
      const c = await api('/configs');
      if (mine !== chipSeq) return;
      const chip = (st.families.find(x => x.id === fam) || {}).chip;
      $('config').innerHTML = c.configs.filter(x => !chip || !x.chip || x.chip === chip)
        .map(x => `<option value="${esc(x.configuration)}">${esc(x.name || x.configuration)} (${esc(x.chip || '?')})</option>`).join('')
        || `<option value="">${esc(t('— none for this chip —'))}</option>`;
    } catch { /* the advanced part stays empty */ }
    if (fam && mine === chipSeq) prepare(true, mine);
  }
  $('family').addEventListener('change', chipChanged);
  $('flash').addEventListener('change', chipChanged);
  $('btn-prepare').addEventListener('click', () => prepare(false));
  $('btn-config').addEventListener('click', () => build($('config').value));

  // auto: only look — show Install when the image is built, else say a build is needed
  async function prepare(auto, mine = chipSeq) {
    const fam = $('family').value;
    if (!fam) { $('prepare-state').textContent = t('choose the chip first'); return; }
    try {
      const p = await api(`/bootstrap/${fam}?flash=${encodeURIComponent($('flash').value)}`, { method: 'POST' });
      if (mine !== chipSeq) return;               // another chip was chosen meanwhile
      if (p.built) { ready(p.configuration, t('ready — built earlier, nothing changed')); return; }
      if (auto) { $('prepare-state').textContent = t('{config}: not built yet — Build it (2–3 minutes)', { config: p.configuration }); return; }
      await build(p.configuration);
    } catch (e) { $('prepare-state').textContent = e.message; }
  }
  async function build(configuration) {
    if (!configuration) return;
    const log = $('build-log');
    log.hidden = false; log.textContent = '';
    $('btn-prepare').disabled = true;
    try {
      const started = await api('/builds', { method: 'POST', body: JSON.stringify({ configuration }) });
      const job = await followBuild(started.id, log, j => { $('prepare-state').textContent = `${j.step || t('building')} ${configuration}…`; });
      if (job.status === 'success') ready(configuration, t('ready'));
      else $('prepare-state').textContent = job.error ? t('the build failed: {error} — see the log', { error: job.error }) : t('the build failed — see the log');
    } catch (e) { $('prepare-state').textContent = e.message; }
    $('btn-prepare').disabled = false;
  }
  function ready(configuration, text) {
    st.prepared = configuration;
    $('prepare-state').textContent = `${configuration}: ${text}`;
    step(3);
    installSlot();
  }

  // ── 3 install ─────────────────────────────────────────────────────────────
  function installSlot() {
    if (!st.prepared) {
      $('install-slot').innerHTML = `<p class="hint">${esc(t('Choose the chip first: the image is checked, and built if it has to be.'))}</p>`;
      return;
    }
    const b = document.createElement('esp-web-install-button');
    b.manifest = `/nodes/api/manifest/${encodeURIComponent(st.prepared)}`;
    b.innerHTML = `<button slot="activate" class="primary">${esc(t('Install over USB'))}</button>`
      + `<span slot="unsupported">${esc(t('This browser cannot flash over USB: Chrome or Edge, over https.'))}</span>`
      + `<span slot="not-allowed">${esc(t('Flashing over USB needs https.'))}</span>`;
    $('install-slot').replaceChildren(b);
    watch();
  }

  // a file of one's own, written with esptool-js
  $('btn-flash-file').addEventListener('click', async () => {
    const file = $('file').files[0], state = $('flash-state'), bar = $('flash-progress');
    if (!file) { state.textContent = t('choose a .bin file'); return; }
    const address = Number($('offset').value.trim());
    if (!Number.isInteger(address) || address < 0) { state.textContent = t('the address is a number: 0x0, 0x10000…'); return; }
    let transport = null;
    try {
      const data = new Uint8Array(await file.arrayBuffer());
      const port = await navigator.serial.requestPort();
      transport = new Transport(port, true);
      const loader = new ESPLoader({ transport, baudrate: 460800, romBaudrate: 115200, terminal: { clean() {}, writeLine() {}, write() {} } });
      state.textContent = t('connecting… ({chip})', { chip: await loader.main() });
      bar.hidden = false; bar.value = 0;
      await loader.writeFlash({ fileArray: [{ data, address }], flashMode: 'keep', flashFreq: 'keep', flashSize: 'keep',
        eraseAll: $('erase').checked, compress: true,
        reportProgress: (_i, written, total) => { bar.value = Math.round(written / total * 100); state.textContent = t('writing {pct} %', { pct: bar.value }); } });
      await loader.after('hard_reset');
      state.textContent = t('written: {file} ({bytes} bytes) at 0x{address} — the board restarts', { file: file.name, bytes: data.length, address: address.toString(16) });
      watch();
    } catch (e) {
      state.textContent = e.name === 'NotFoundError' ? t('no port chosen') : t('failed: {error}', { error: e.message });
    } finally {
      if (transport) await transport.disconnect().catch(() => {});
    }
  });

  // ── 4 on the network → 5 configure ────────────────────────────────────────
  function watch() {
    const mac = st.detected && st.detected.mac;
    const fresh = [...store.nodes.values()].filter(n => (mac ? n.mac === mac : (n.first_seen || 0) >= st.startedAt) && n.online
      && (n.last_seen || 0) >= st.startedAt);
    if (!fresh.length) {
      $('waiting').innerHTML = `<p class="hint">${mac ? t('Waiting for {mac} to announce itself (a few seconds after it joins the Wi-Fi)…', { mac: `<code>${esc(fmtMac(mac))}</code>` })
        : esc(t('Waiting for a new board to announce itself (a few seconds after it joins the Wi-Fi)…'))}</p>`;
      return;
    }
    step(5);
    $('waiting').innerHTML = fresh.map(n => `<div class="banner ok-banner">${t('{name} is on the network ({ip}, {rssi} dBm).', { name: `<b>${esc(displayName(n))}</b>`, ip: esc(n.ip || '?'), rssi: esc(n.rssi ?? '?') })}
      <a class="button primary" href="#/config/new?mac=${n.mac}&family=${esc(n.chip || '')}">${esc(t('Configure it now'))}</a>
      <a class="button" href="#/node/${n.mac}">${esc(t('Open the node'))}</a></div>`).join('');
  }
  watch();
  return subscribe(what => { if (what === 'node' || what === 'all') watch(); });
}
