# Glosar

*Celelalte documente sunt în engleză; acesta și [primii pași](getting-started.md) sunt și în română.*

Cuvintele pe care le folosește acest serviciu, pe înțeles.

| Cuvânt | Înseamnă |
|---|---|
| **nod** | o placă ESP care rulează firmware-ul nostru, recunoscută după adresa ei MAC. Vorbește cu brokerul sub `mbg/nodes/<mac>/` |
| **ESP32, S2, S3, C3, C6, ESP8266** | familiile de cipuri care pot fi nod. Profilul plăcii spune ce cip are |
| **imaginea de bază** | firmware-ul pe care un nod nou îl primește primul, prin USB: Wi-Fi, se anunță singur, primește actualizări. Încă fără intrări și ieșiri |
| **configurație** | ce i se spune unui nod că are: placa, releele, intrările, senzorii, magistralele. Salvată ca fișier YAML și compilată în firmware |
| **asistent** | editorul unei configurații din această pagină (Configurații, sau Edit in the wizard) |
| **YAML** | formatul text al configurațiilor ESPHome. Asistentul îl scrie; îl poți citi în previzualizare |
| **compilare** | transformarea unei configurații în firmware. Durează câteva minute; rezultatul se păstrează |
| **actualizare (OTA)** | nodul descarcă o compilare nouă prin rețea și repornește pe ea („over the air"). Wi-Fi-ul i se păstrează |
| **revenire** | instalarea din nou a unei compilări mai vechi (Firmware → Install this build) |
| **profil de placă** | ce leagă o placă în jurul ESP-ului ei: pe ce pin e fiecare releu, intrare și LED, ce e rezervat, ce trebuie știut. În Plăci; oricine poate scrie unul ([board-profiles.md](board-profiles.md)) |
| **GPIO** | un pin al cipului ESP. Unii nu pot fi ieșiri, alții decid cum pornește cipul (**pini de strapping**) |
| **expander** | un cip pe magistrala I2C a plăcii care adaugă pini (PCF8574, MCP23017…) |
| **entitate** | un lucru pe care un nod îl raportează sau care i se comandă: un releu (switch), o intrare (binary sensor), un senzor, un nivel (number) |
| **releu / ieșire** | ceva ce nodul pornește și oprește. Releele pornesc **oprite** după o repornire |
| **intrare** | un contact pe care nodul îl citește: pornit sau oprit |
| **1-Wire, DS18B20** | o magistrală pentru senzori de temperatură, mai mulți pe un fir; fiecare senzor are adresa lui. Nodul listează ce găsește |
| **intrare analogică** | o tensiune sau un curent pe care nodul îl măsoară (0–10 V, 4–20 mA), scalat de divizorul plăcii |
| **DAC / PWM** | o ieșire care e un nivel, nu pornit/oprit (0–10 V, un variator) |
| **bridge RS485** | nodul trece o magistrală RS485 către gateway prin rețea, ca gateway-ul să citească dispozitivele Modbus de pe ea ([rs485-bridge.md](rs485-bridge.md)) |
| **CAN** | o magistrală folosită de baterii, invertoare și vehicule; nodul o citește și trimite pe ea doar dacă i se permite ([can-bus.md](can-bus.md)) |
| **fail-safe** | fiecare ieșire se oprește când nodul nu a ajuns la broker o vreme (60 s implicit), și după o pornire fără broker, și rămâne oprită până revine brokerul |
| **broker (MQTT)** | nodul de mesaje prin care vorbesc toate nodurile și gateway-ul |
| **anunț** | mesajul pe care fiecare nod îl trimite în fiecare minut: cine e, firmware-ul, IP-ul, semnalul |
| **online / offline** | dacă nodul e conectat acum la broker. Brokerul spune offline în numele lui când acesta cade (**ultima lui voință**, last will) |
| **Improv** | predarea numelui și parolei Wi-Fi către un nod prin cablul USB, la prima instalare |
| **MBG, gateway-ul** | Multi-Bus Gateway: citește dispozitive (Modbus, HTTP, MQTT) și noduri, după ce îi sunt trimise |
| **șablon** | în MBG, harta unui tip de dispozitiv: ce valori are și unde sunt. Al unui nod e făcut din configurația lui |
| **câmp canonic / semnificație** | un nume pe care gateway-ul îl cunoaște pentru o mărime (`supply_temp`, `power_active_total`). O citire cu semnificație e găsită de dashboard-uri și reguli pe orice placă |
| **token de serviciu** | cum se autentifică acest serviciu în MBG, numit `mbg-esphome`, creat în MBG la Settings → Security |
| **ESPHome** | framework-ul de firmware open-source pe care îl rulează nodurile. Acest serviciu compilează cu el |
| **ESPHome Builder** | editorul propriu al ESPHome, pentru ce nu acoperă asistentul (admini) |
| **roluri: viewer, operator, admin** | viewer citește; operator poate și comuta entități; admin poate și configura, compila și actualiza |
