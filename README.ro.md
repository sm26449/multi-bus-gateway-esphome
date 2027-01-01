# multi-bus-gateway-esphome

**Noduri ESP pentru [Multi-Bus Gateway](https://github.com/sm26449/multi-bus-gateway), fără să scrii YAML.** Conectezi un ESP la
calculator, îl instalezi din browser, spui ce e legat la el, iar releele, senzorii și magistralele lui RS485 și CAN devin
citiri și comenzi în gateway.

*[English](README.md)* · [Documentație](docs/README.md) (în engleză) · [Primii pași](docs/getting-started.ro.md) ·
[Glosar](docs/glossary.ro.md) · AGPL-3.0-or-later

E un **proiect separat** de gateway: depozit, containere și versiuni proprii. Gateway-ul merge fără el. El nu merge fără
gateway, al cărui login îl folosește. Construiește firmware cu [ESPHome](https://esphome.io) și nu e afiliat cu ESPHome.

> **Stadiu: 0.1.0, prima versiune.** Rulează într-o singură instalație reală. Citește [ce s-a testat](#ce-s-a-testat-și-ce-nu)
> înainte să legi ceva important.

## Ce face

- **Instalează din browser.** *Conectează și identifică* citește cipul prin USB; se scrie imaginea de bază, apoi rețeaua Wi-Fi
  pe același cablu. Parola Wi-Fi nu ajunge la server.
- **Un asistent pentru hardware.** Alegi placa și dai nume intrărilor și ieșirilor. Știe ce pini sunt liberi, avertizează la
  cei riscanți și verifică tot înainte de compilare.
- **Găsește nodurile prin MQTT,** peste subrețele și din spatele unui NAT, și tot așa le actualizează: fiecare nod își descarcă
  imaginea, câte unul pe rând, iar prima eroare le oprește pe restul.
- **Protejează instalația când cade rețeaua:** ieșiri oprite la pierderea brokerului, relee interblocate, protecție la îngheț
  sau termostat local pe un releu.
- **Magistrale:** RS485 ca port Modbus RTU transparent pentru gateway; CAN ca SLCAN sau decodat în citiri. Trimiterea e
  oprită dacă nu o permiți.
- **Un exemplu pentru rețea și generator** (de probă, nerulat încă într-un tablou real): o placă ce pornește generatorul, mută consumatorii pe el și înapoi.
  [Cablare și ghid](examples/generator-transfer/README.ro.md).
- **Trimite nodul în gateway** ca șablon și dispozitiv; ieșirile devin comenzi, în spatele protecțiilor gateway-ului.

## Plăci

**Cipuri:** ESP32, S2, S3, C3, C6 și ESP8266. ESP32-H2 și P4 nu au Wi-Fi; C2, C5 și C61 nu sunt încă suportate.

**15 profile de plăci:** KinCony KC868-A2, A2v3, A4, A4S, A6, A6v3, A16, A16v3; LilyGO T-Relay (4 și 8 relee), T-CAN485,
T-2CAN, T-2CAN FD, T-Connect, T-Connect Pro. Orice altă placă merge ca placă generică a cipului ei sau cu
[un profil făcut de tine](docs/board-profiles.md). Tabelul complet: [boards/README.md](boards/README.md).

### Ce s-a testat și ce nu

| | |
|---|---|
| **Pe hardware real** | LilyGO T-Relay ESP32 (4 relee): instalat, actualizat prin rețea, citit de gateway. KinCony KC868-A4: rulează ca nod, cu relee și senzori 1-Wire |
| **Doar de ESPHome** | celelalte 13 profile: scrise după documentele producătorului și acceptate de validarea ESPHome 2026.12.2. **Nimeni nu le-a verificat pe placă.** Unde documentele se contrazic, asistentul avertizează și spune ce să măsori |
| **Doar în simulare** | punțile RS485 și CAN: componentele noastre rulează pe platforma „host" a ESPHome, cu magistrale simulate (`scripts/test_firmware.sh`), nu pe o magistrală reală |

Măsoară înainte să legi o sarcină și păstrează protecțiile hardware (siguranțe, contactoare, termostate) care nu depind de un nod.

## Pornire rapidă

Ai nevoie de:
- un **Multi-Bus Gateway** (testat cu 3.102.1) în Docker, **cu login-ul pornit**, și Docker Compose v2;
- **brokerul MQTT** al lui, accesibil din rețeaua nodurilor, cu conturi limitate printr-un ACL (pasul 2);
- un **reverse proxy** în fața gateway-ului; dacă nu ai, proiectul aduce Traefik (pasul 4);
- **Chrome sau Edge** pe un calculator, pentru pașii prin USB;
- câțiva GB pe disc și răbdare la prima compilare: descarcă uneltele fiecărei familii de cipuri.

**1. Descarcă-l și generează secretele.**

```sh
git clone https://github.com/sm26449/multi-bus-gateway-esphome.git
cd multi-bus-gateway-esphome
cp .env.example .env && chmod 600 .env
for v in COMPILER_TOKEN PROXY_SECRET MQTT_PASSWORD NODE_MQTT_PASSWORD; do sed -i "s/^$v=$/$v=$(openssl rand -hex 32)/" .env; done
```

**2. Fă două conturi în broker,** unul pentru serviciu și unul pentru noduri. Cu brokerul inclus în gateway, din folderul
gateway-ului; fiecare comandă cere o parolă, cea din `.env`:

```sh
docker exec -it mbg-mosquitto mosquitto_passwd /mosquitto/data/passwd mbg-esphome    # MQTT_PASSWORD
docker exec -it mbg-mosquitto mosquitto_passwd /mosquitto/data/passwd mbg-node       # NODE_MQTT_PASSWORD
```

Apoi copiază [examples/mosquitto/acl.example](examples/mosquitto/acl.example) în `mosquitto/config/acl` al gateway-ului, pune în
el utilizatorul de broker al gateway-ului, adaugă un bloc pentru fiecare alt cont folosit, adaugă linia
`acl_file /mosquitto/config/acl` în `mosquitto.conf` și repornește brokerul. **Nu sări peste ACL:** parola nodurilor se poate
citi din orice placă, iar fără ACL deschide tot brokerul.

**3. Completează `.env`:** `MBG_NETWORK` (comanda care o găsește e în fișier) și `NODE_MQTT_HOST`, adresa din LAN la care
nodurile găsesc brokerul.

**4. Login-ul.** Pagina nu are unul propriu: un reverse proxy întreabă gateway-ul la fiecare cerere.
- **Nu ai proxy:** decomentează `COMPOSE_PROFILES=proxy` și setează `GATEWAY_HOST` în `.env`.
- **Ai Traefik sau Caddy:** adaugă ruta din [docs/reverse-proxy.md](docs/reverse-proxy.md) și dă-i
  `PROXY_SECRET`.

**Nu publica niciodată portul 8090** și ține `PROXY_SECRET` doar între proxy și acest serviciu: cu el, cine ajunge la port e
admin.

**5. Pornește-l** și deschide `https://<numele gateway-ului>/nodes/`:

```sh
docker compose pull        # or: docker compose build
docker compose up -d
docker compose ps
```

**6. Fă cele trei verificări** din [docs/reverse-proxy.md](docs/reverse-proxy.md#check-it), apoi [instalează primul
nod](docs/getting-started.ro.md).

**Ca să trimiți noduri în gateway,** fă acolo un token de serviciu (Setări → Securitate → Token-uri de serviciu, rol admin),
pune-l în `.env` ca `MBG_TOKEN` și rulează `docker compose up -d` ([docs/mbg-integration.md](docs/mbg-integration.md)).

## Securitate

- **Un singur port publicat de serviciu, 8091,** pentru descărcarea actualizărilor: adrese aleatoare valabile 15 minute, fără pagină.
- **Pagina și API-ul** se văd doar prin proxy, cu rolurile gateway-ului: viewer vede tot în afară de secrete, operator comută
  ieșiri, admin face restul.
- **Compilatorul** ține parolele scrise în firmware. Nu are port publicat și cere un token.
- **O placă furată** dezvăluie contul de broker al nodurilor, parola de actualizare și parola Wi-Fi.
- **Lipsuri cunoscute,** între ele secrete comune tuturor nodurilor și HTTP și MQTT necriptate în LAN:
  [docs/security.md](docs/security.md#known-gaps). Nu îl expune pe internet.

Pentru a raporta o problemă: [SECURITY.md](SECURITY.md).

## Limite

- Are nevoie de login-ul Multi-Bus Gateway; altul nu există.
- O singură compilare odată. Web Serial merge doar în Chrome și Edge, prin HTTPS.
- Actualizările sunt verificate cu MD5, nu semnate.
- Schimbarea adresei brokerului, a adresei de actualizare sau a contului nodurilor cere recompilarea și actualizarea tuturor nodurilor.
- Imaginile sunt publicate la fiecare versiune (amd64 și arm64). Cea a compilatorului conține imaginea ESPHome, deci e mare.

## Licență

[AGPL-3.0-or-later](LICENSE). Dacă îl modifici și îl oferi altora prin rețea, oferă-le și codul tău.

Componentele altora își păstrează licența ([NOTICE](NOTICE)): esp-web-tools și esptool-js (Apache-2.0), cu programele de scriere
Espressif incluse, unele GPL-2.0-or-later. ESPHome, din imaginea compilatorului, e MIT și GPL-3.0: firmware-ul construit îl
conține, deci distribuirea lui vine cu condițiile GPL-3.0.
