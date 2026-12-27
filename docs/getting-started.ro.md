# Primii pași

*Celelalte documente sunt în engleză; acesta și [glosarul](glossary.md) sunt și în română.*

De la o placă ESP abia scoasă din cutie până la releele și senzorii ei în gateway. Cuvintele **îngroșate** sunt în
[glosar](glossary.md).

## 1. De ce ai nevoie

- **O placă ESP.** Cel mai simplu e una care are profil în **Plăci** (LilyGO T-Relay, KinCony KC868…): asistentul știe
  deja ce are conectat. Orice placă ESP32, S2, S3, C3, C6 sau ESP8266 merge și cu un profil generic.
- **Chrome sau Edge pe un calculator** cu port USB, doar pentru prima scriere. Firefox și Safari nu pot ajunge la un
  dispozitiv USB dintr-o pagină.
- **Un cablu USB care transmite date**, nu unul doar de încărcare. Unele plăci au nevoie de un adaptor (T-Relay are
  nevoie de T-U2T); profilul ei spune asta.
- **Rețeaua Wi-Fi** în care va funcționa placa: numele și parola ei.

## 2. Adaugă un nod

**+ Adaugă un nod** (admin) duce placa de la nouă la online, o singură dată, prin USB:

1. **Conectează** placa și apasă **Conectează și identifică**. Browserul întreabă ce port serial. Dacă nu apare nimic:
   - încearcă alt cablu;
   - ține apăsat butonul **BOOT** al plăcii în timp ce o conectezi.
2. **Cipul e identificat** și se oferă **imaginea de bază** potrivită (**Compilează-l** întâi, dacă nu a fost compilată
   niciodată). **Instalează prin USB** o scrie (un minut-două).
3. **Wi-Fi:** programul de instalare cere rețeaua și parola și le dă plăcii prin cablu (**Improv**). Fără cablu,
   placa deschide un hotspot, **MBG node setup**, protejat de o parolă (un admin o citește cu **Login pagina nodului**, dreapta sus): conectează-te la el de pe telefon și alege rețeaua acolo.
4. **Nodul apare singur în Noduri**, online, cu MAC-ul și IP-ul lui. De acum, nimic nu mai are nevoie de cablu.

## 3. Configurează-l

Un nod cu imaginea de bază doar se anunță. **Configurează-l** ca să-i dai intrări și ieșiri:

1. **Alege placa.** Intrările și ieșirile ei fixe (relee, intrări, LED-uri) sunt completate pentru tine. Pe o placă
   generică, adaugă ce ai conectat: **+ Adaugă** un releu, o intrare, o magistrală 1-Wire, o intrare analogică…
2. **Conectează corect:** **Cum se cablează** de pe fiecare rând spune ce unde se leagă ([wiring.md](wiring.md)).
3. **Numește fiecare lucru** cum îl vei căuta („Pompă C1", „Temperatură tur"). Numele devine topicul lui MQTT.
4. **Citește partea din dreapta:**
   - erorile opresc salvarea, explicate în cuvinte;
   - avertismentele nu (un releu pe un pin de boot, un domeniu pe care nu l-a confirmat nimeni);
   - previzualizarea YAML este ce va rula nodul.
5. **Salvează, apoi compilează** (câteva minute prima dată), apoi **actualizează nodul prin rețea**. Nodul își
   descarcă singur noul firmware și repornește, păstrându-și Wi-Fi-ul.
6. **Opțional: o semnificație în MBG** pentru fiecare citire (`supply_temp`…), ca gateway-ul să o numească la fel pe
   orice placă ([mbg-integration.md](mbg-integration.md)).

**Fail-safe-ul:** fiecare ieșire se **oprește** când nodul nu a ajuns la broker timp de un minut (60 s implicit,
setat per configurație): după o pană a brokerului, și după o pornire fără broker. Până revine brokerul le ține
oprite: o ieșire pornită din pagina proprie a nodului se oprește din nou în 5 s. Un nod căruia nu i se mai poate
spune ce să facă nu ține o pompă pornită.

## 4. Pagina nodului

Apasă pe un nod din listă:

| Fila | Ce arată |
|---|---|
| Prezentare | dacă e online, placa, IP-ul, semnalul, firmware-ul, ultimul răspuns dat; memoria, repornirile și semnalul din ultima zi |
| Entități | releele, intrările și senzorii lui, live. Comutarea unui releu cere rolul de **operator** |
| Configurație | cu ce a fost configurat; **Editează în asistent** |
| Firmware | dacă rulează ultima compilare; **Compilează**, **Actualizează nodul**, compilări mai vechi la care poți reveni |
| Jurnal | avertismentele și erorile lui pe măsură ce le scrie; **Info** sau **Debug** pentru 10 minute ([health-and-alerts.md](health-and-alerts.md)) |
| În MBG | nodul în gateway: trimite-l, actualizează-l ([mbg-integration.md](mbg-integration.md)) |
| Istoric | tot ce i s-a întâmplat |
| Acțiuni | repornire, resetare la fabrică, uitare |

## 5. Actualizări și revenire

- **„Actualizare disponibilă"** în listă înseamnă că există o compilare mai nouă a configurației lui: **Actualizează** pe
  pagina lui, sau selectează mai multe noduri în listă și actualizează-le împreună: pe rând, fiecare revenit pe noua
  compilare înainte de următorul, oprit la primul care eșuează ([actualizări în etape](health-and-alerts.md#6-staged-updates)).
- **„Trebuie compilat"** înseamnă că s-a schimbat configurația (sau nucleul nodului, sau ESPHome) de la ultima
  compilare: **compilează** întâi.
- **Revenire:** Firmware → **Instalează această compilare** pe o compilare mai veche. Se păstrează ultimele cinci compilări
  reușite ale fiecărei configurații.
- **Versiunile unei configurații:** asistentul păstrează fiecare salvare; **Restaurează** face dintr-una mai veche
  versiunea curentă ([history.md](history.md)).

## 6. Când ceva nu merge

| Vezi | Probabil | Fă |
|---|---|---|
| nodul e **offline** | fără alimentare, în afara Wi-Fi-ului, sau brokerul nu e accesibil | verifică alimentarea și semnalul; ieșirile lui sunt oprite de fail-safe |
| un releu nu comută | rolul tău e viewer, sau nodul e offline | cere unui admin rolul de operator |
| o compilare eșuează | o eroare în configurație pe care asistentul nu a putut-o prevedea | citește log-ul de la compilare; **Încearcă** pe placă, sau cere ajutor cu log-ul |
| nodul nu revine după o actualizare | noul firmware nu pornește | oprește-l și pornește-l; instalează o compilare mai veche prin USB |
| ESPHome **indisponibil** (dreapta sus) | containerul compilatorului e oprit | un admin îl repornește ([operations.md](operations.md)) |

**Ajutor pe fiecare pagină:** **?** din dreapta sus deschide partea din documentație despre pagina pe care ești.
