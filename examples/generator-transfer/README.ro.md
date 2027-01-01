# De la rețea la generator și înapoi

Când pică rețeaua, placa asta deschide contactorul de rețea, pornește un generator și mută consumatorii pe el. După ce
rețeaua a fost bună cinci minute, îi mută înapoi, lasă generatorul să se răcească și îl oprește. Pentru asta nu are nevoie
nici de rețea de date, nici de gateway; cu [Multi-Bus Gateway](https://github.com/sm26449/multi-bus-gateway) vezi ce face și poți cere un test.

> **Versiune preliminară.** Logica e verificată în simulare (mii de defecte la întâmplare, fire rupte sau atinse, contacte
> sudate), iar configurația se compilează și rulează pe un calculator. **Încă nu a mers într-un tablou adevărat.** Dacă construiești unul, spune-ne cum a fost.

> **Aici se lucrează la 230/400 V. Se poate muri.** Și nu doar tu: un generator care ajunge în rețea pune sub tensiune linia la
> care cineva repară pana. Tabloul îl proiectează, îl leagă și îl măsoară un electrician autorizat, după normele din țara ta;
> s-ar putea ca operatorul de rețea să trebuiască anunțat sau să fie nevoie de acordul lui. Dacă ai îndoieli, cumpără un
> comutator de transfer certificat (IEC 60947-6-1) și folosește placa doar ca să pornească generatorul și să supravegheze.

**E pentru tine?** Nu, dacă invertorul tău hibrid are intrare de generator: folosește-o pe aceea. Nu se potrivește, fără
modificări, nici la un generator fără pornire electrică sau fără contact de pornire la distanță pe două fire („contact închis = merge”).

[English](README.md)

## Ce ține cele două surse despărțite

Trei bariere. **Primele două sunt cablaj și trebuie să existe; placa e doar a treia.**

1. **Interblocaj mecanic** între cele două contactoare: kitul aceluiași producător, pentru perechea aceea.
2. **Interblocaj electric**: un contact NC *oglindă* al fiecărui contactor în circuitul bobinei celuilalt. Un contact auxiliar
   obișnuit se poate închide la loc deși un contact de putere e sudat; unul oglindă nu.
3. **Placa** închide partea generatorului doar cât timp contactorul de rețea e *dovedit* deschis, printr-un contact închis când
   el e deschis. Un fir rupt înseamnă „nedovedit” și nu se închide nimic.

## Piese

| | |
|---|---|
| Placa | KinCony KC868-A6 (ESP32, 6 relee, 6 intrări) |
| Alimentarea ei | 12 V c.c. stabilizat, dintr-un mic UPS de curent continuu cu bateria lui. Încărcătorul se alimentează din **partea consumatorilor**, după K1 și K2, ca să îl încarce și generatorul. Nu din bateria de pornire a generatorului: tensiunea ei scade la fiecare pornire. Pune o siguranță sau un întrerupător, ca să poți opri placa cu mâna |
| K1, K2 | două contactoare, cu curentul nominal AC-1 pentru toată sarcina și AC-3 pentru motoarele din ea; cu kitul de interblocaj mecanic al producătorului. Se comută și nulul: **2 poli** la monofazat, **4** la trifazat. Fiecare are nevoie de cel puțin două contacte auxiliare NC de tip *contact oglindă* (IEC 60947-4-1, anexa F); K2, de trei, dacă ai invertoare pe partea consumatorilor |
| Releu de protecție rețea | urmărește tensiunea, frecvența și fazele; două contacte, deschise când releul nu e alimentat. Pune-i timpul de reconectare **mai scurt decât `grid_lost`**: altfel, orice întrerupere scurtă pornește generatorul (dacă operatorul cere unul mai lung, mărește `grid_lost` peste el). `grid_back` se numără după el |
| Releu de tensiune generator | la bornele generatorului, înainte de K2; tensiune **și frecvență**, la trifazat toate fazele și succesiunea lor; un contact |
| Relee intermediare | când bobina contactorului cere mai mult decât pot comuta releele plăcii (contează valoarea AC-15, nu cei 10 A). Cel pentru R1 e comandat de contactul **NO** al lui R1 și are contactul lui **NC** în circuitul bobinei K1, ca partea de rețea să meargă și fără alimentare. Pe fiecare bobină de c.a., un circuit RC sau un varistor, în paralel cu bobina, niciodată cu un contact |
| Selector | AUTO / OPRIT, cu trei contacte |
| Protecții | câte un întrerupător automat înaintea fiecărui contactor; diferențiale care funcționează și cu legarea la pământ a generatorului |

## Legături

Bobinele (A1–A2). Fiecare bobină e alimentată **din sursa ei**, deci contactorul cade singur când sursa aceea dispare:

```text
REȚEA L ──[automat general]──┬── K1, contacte principale ── consumatori
                             ├── releu de protecție: măsoară aici
                             └──[siguranță de comandă]──[releu protecție]──[R1: COM–NC]──[K2 oglindă NC]──( bobina K1 )── REȚEA N

GEN   L ──[automat general]──┬── K2, contacte principale ── consumatori
                             ├── releu de tensiune generator: măsoară aici
                             └──[siguranță de comandă]──[selector AUTO]──[R2: COM–NO]──[K1 oglindă NC]──( bobina K2 )── GEN N

                        K1  ══ interblocaj mecanic ══  K2

pornire la distanță generator ──[selector AUTO]──[R3: COM–NO]── pornire la distanță generator
```

REȚEA N și GEN N se iau dinaintea contactoarelor, fiecare de la sursa ei. Ambele relee măsoară după întrerupătorul automat
general și înainte de contactor. Deci și declanșarea întrerupătorului de rețea pornește generatorul: dacă a declanșat din cauza
unui scurtcircuit la consumatori, generatorul primește același scurtcircuit, iar întrerupătorul lui trebuie să îl poată deconecta.

R1 se folosește pe contactul **NC**: cu placa nealimentată, partea de rețea merge ca și cum placa n-ar fi. Dacă placa se
blochează cu R1 anclanșat, OPRIT s-ar putea să nu îl elibereze: taie alimentarea plăcii.

| Releu | Anclanșat când | Merge la |
|---|---|---|
| R1 | partea de rețea e ținută deschisă | contactul **NC**, care întrerupe atunci circuitul bobinei K1 |
| R2 | partea generatorului trebuie închisă | contactul NO, în circuitul bobinei K2 |
| R3 | generatorul trebuie să meargă | contactul NO, la pornirea la distanță |
| R4 | există un defect | hupă sau lampă |
| R5 | consumatorii sunt pe rețea | invertoarele au voie să meargă (mai jos) |

| Intrare (contact la GND) | Închis înseamnă | De la |
|---|---|---|
| DI1 | rețeaua e bună | al doilea contact al releului de protecție |
| DI2 | K1 e **deschis** | un contact oglindă NC al lui K1, altul decât cel din bobina K2 |
| DI3 | K2 e **deschis** | un contact oglindă NC al lui K2, altul decât cel din bobina K1 |
| DI4 | generatorul dă tensiune | releul de tensiune al generatorului |
| DI5 | generatorul are o alarmă | contactul lui de alarmă; nimic, dacă nu are |
| DI6 | selectorul e pe AUTO | al treilea contact al selectorului |

Intrările lucrează la 12 V și câțiva mA. Alege contacte auxiliare potrivite pentru asta (multe contactoare de putere cer minimum
17 V și 5 mA) sau pune între ele un releu mic cu contacte aurite, anclanșat **cât contactorul e deschis**, ca un fir rupt să
însemne tot „nedovedit”. Ține firele acestea separate de cele de 230 V și nu amesteca cele două tensiuni în același bloc de
contacte auxiliare decât dacă producătorul permite.

**Invertoarele solare.** Un invertor on-grid aflat pe partea consumatorilor ia generatorul drept rețea și debitează în el, ceea ce
îl poate distruge. Locul sigur e pe **partea de rețea** a lui K1. Dacă trebuie să rămână la consumatori, pune-i un contactor pe
partea de c.a., cu bobina alimentată prin R5 **în serie cu încă un contact auxiliar NC al lui K2**, ca un singur releu sudat să nu
fie de ajuns. R5 se deschide imediat ce dispare rețeaua și când placa e oprită. Intrarea de validare a invertorului se
folosește în plus, nu în locul contactorului.

**Invertoare hibride și baterii.** Ieșirea de backup a unui invertor hibrid e o a treia sursă. Tabloul acesta separă doar două: nu
o lega niciodată pe partea consumatorilor, după K1 și K2.

**Trifazat.** Succesiunea fazelor la generator trebuie să fie aceeași cu a rețelei; verific-o înainte ca K2 să se închidă prima
dată. Nu șunta fazele ca să alimentezi un tablou trifazat dintr-un generator monofazat: nulurile comune pot fi suprasolicitate,
iar motoarele trifazate nu au voie să meargă așa.

**Legarea la pământ: o stabilește electricianul, înainte să cumperi contactoarele.** PE nu se comută niciodată, și nici PEN: se
separă în PE și N înainte de K1. Cât timp alimentează generatorul, protecția nu are voie să depindă de pământul rețelei:
instalația are nevoie de priza ei de pământ. Nulul generatorului se leagă la pământ într-un **singur** punct, pe partea
generatorului față de K2. La un generator cu înfășurarea nelegată la pământ, diferențialul nu declanșează. Un generator mic s-ar
putea să nu dea destul curent ca să declanșeze siguranța automată la scurtcircuit: deconectarea se verifică și pe generator, nu doar pe rețea.

**Generatorul:** afară, departe de ferestre și uși. Gazele lui omoară fără miros; pune în casă un detector de monoxid de carbon.

## Instalare

1. Copiază dosarul lângă configurațiile tale ESPHome și completează `secrets.yaml` (`wifi_ssid`, `wifi_password`,
   `ota_password`, `mqtt_host`, `mqtt_username`, `mqtt_password`).
2. Pune timpii la începutul fișierului `generator-transfer.yaml`. Cu motoare printre consumatori, mărește `dead_time`.
3. `esphome run generator-transfer.yaml`, prin USB, **fără nimic legat la relee**.
4. În MBG: **Dispozitive → Adaugă dispozitiv**, șablonul *Generator transfer (ESP32)*, brokerul tău, topicul `generator/transfer/#`.
   Ca să trimiți comenzi, activează comenzile la dispozitiv.

Contul de pe broker trebuie să scrie în `generator/transfer/state` și `generator/transfer/status` și să citească
`generator/transfer/cmd`. **Cine poate scrie în ultimul îți poate porni generatorul.** Dă-i plăcii un cont separat și lasă doar
gateway-ul să scrie pe acest topic.

## Înainte să te bazezi pe el

Cu consumatorii deconectați, în ordinea asta. Oprește-te la primul pas care nu face ce scrie.

**Totul scos de sub tensiune:** ambele întrerupătoare generale deschise și blocate, generatorul blocat la generator, invertoarele
deconectate, placa nealimentată. Verifică lipsa tensiunii.

1. **Interblocajul mecanic:** apasă K1; K2 nu se poate apăsa. Apoi invers.
2. **Contactele oglindă, cu multimetrul, la bornele plăcii:** DI2–GND închis când K1 e deschis, deschis când K1 e apăsat. La fel DI3 cu K2.
3. **Interblocajul electric, cu multimetrul:** de la borna NC a lui R1 la bobina K1: închis; apasă K2: deschis. De la borna NO a lui
   R2 la bobina K2: închis; apasă K1: deschis.
4. **Selectorul pe OPRIT, cu multimetrul:** circuitul bobinei K2 și cel de pornire la distanță sunt amândouă întrerupte la selector.

**Cu rețeaua prezentă, generatorul încă blocat:**

5. **Placa nealimentată:** K1 se închide, după timpul propriu al releului de protecție.
6. **Fă releul de protecție să declanșeze** (butonul de test sau pragurile), cu întrerupătorul închis: K1 se deschide imediat. Pune-l la loc.
7. **Placa alimentată, AUTO:** după 5 secunde starea e *on grid*; doar R5 e anclanșat.
8. **Leagă DI2 la GND:** după `grid_close` (15 s), defectul e *grid contactor did not close*. Scoate legătura și șterge defectul.

**Cu generatorul deblocat:**

9. **Un test** (din MBG sau cu `test 1` pe topicul `cmd`): generatorul pornește și dă tensiune; K1 nu se mișcă. Înainte de K2,
   măsoară tensiunea și frecvența, verifică să nu fie inversate L și N și, la trifazat, ca succesiunea fazelor să fie aceeași cu
   a rețelei. Închide contactul de alarmă al generatorului: defectul e *generator reports a fault*, iar generatorul se oprește.
   Deschide-l și șterge defectul.
10. **Deschide întrerupătorul de rețea:** K1 se deschide **imediat**. După `grid_lost`, pornire, `warm_up` și `dead_time`, se
    închide K2. **Între întrerupătorul deschis și K1**, măsoară fiecare conductor, inclusiv nulul: nu e tensiune. R5 nu e anclanșat.
11. **Pe generator:** tensiunile la consumatori, diferențialele încercate cu aparatul de măsură și deconectarea la defect.
12. **Închide întrerupătorul de rețea:** după timpul releului de protecție și `grid_back`, K2 se deschide, iar K1 se închide **după
    `dead_time`**. Dacă K1 îl urmează imediat, R1 nu e în circuitul bobinei lui. Generatorul se oprește după `cool_down`.
13. **Scoate firul de la DI2, la placă, apoi deschide întrerupătorul de rețea:** generatorul pornește, dar K2 **rămâne deschis**;
    defectul e *grid contactor did not open*. Pune firul la loc; selectorul pe OPRIT și înapoi pe AUTO.
14. **Pe generator, pune selectorul pe OPRIT:** K2 se deschide imediat și generatorul se oprește. Înapoi pe AUTO.
15. **Pe generator, taie alimentarea plăcii:** K2 se deschide și generatorul se oprește; K1 se închide dacă există rețea.

Apoi cu consumatorii. Fă un test în fiecare lună, altfel nu va porni în ziua în care ai nevoie. Testul nu mișcă însă contactoarele:
de două ori pe an, deschide întrerupătorul de rețea și lasă-l să facă un transfer complet. O dată pe an, repetă pașii 1–4.

## Ce face, exact

| Stare | Trece mai departe când |
|---|---|
| starting up (inițializare) | 5 s |
| off (oprit) | selectorul e pe AUTO |
| on grid (pe rețea) | dispare rețeaua |
| grid lost (rețea pierdută) | lipsește de 10 s |
| starting generator (pornește generatorul) | dă tensiune; dacă nu, în 60 s, e oprit |
| waiting to start again (așteaptă să reîncerce) | 15 s; trei încercări în total |
| warming up (se încălzește) | tensiunea lui a ținut 30 s fără pauză; dacă rețeaua a revenit între timp, consumatorii nu se mută |
| opening grid side (deschide contactorul de rețea) | K1 dovedit deschis pe tot timpul mort |
| closing generator side (închide contactorul de generator) | K2 nu mai apare deschis |
| on generator (pe generator) | rețeaua a fost bună 5 minute **fără nicio pauză**; sau tensiunea lui a lipsit 2 s (o nouă pornire); sau K2 a căzut (revine după timpul mort, când tensiunea lui a fost stabilă cât o încălzire; a treia oară e defect) |
| opening generator side (deschide contactorul de generator) | K2 dovedit deschis pe tot timpul mort |
| cooling down (se răcește) | 3 minute, cu K1 lăsat să se închidă |
| test run (test) | 10 minute sau oprit din MBG, fără răcire; dacă pică rețeaua, folosește generatorul |

**Un defect** oprește generatorul, pornește hupa și așteaptă un om. **Rețeaua poate reveni singură la consumatori**, cu o singură
excepție: cât timp K2 nu e dovedit deschis. Defectul se păstrează și după o repornire. Se șterge din MBG sau punând selectorul pe
OPRIT două secunde și înapoi; dacă rețeaua tot lipsește, generatorul pornește atunci din nou.

| Defect | Unde te uiți |
|---|---|
| generator did not start (generatorul nu a pornit) | combustibil, baterie, comutatorul lui pe AUTO, firele de pornire la distanță, DI4 |
| generator reports a fault (generatorul anunță o alarmă) | panoul lui |
| generator stopped under load (s-a oprit sub sarcină) | suprasarcină, combustibil; apare după ultima încercare sau când o cădere de tensiune a făcut K2 să cadă de trei ori |
| grid contactor did not open (contactorul de rețea nu s-a deschis) | K1 sudat sau firul de la DI2 |
| generator contactor did not close (contactorul de generator nu s-a închis) | bobina K2 și siguranța ei, întrerupătorul generatorului, interblocajele, contactul selectorului, firul de la R2 |
| **generator contactor did not open (contactorul de generator nu s-a deschis)** | K2 sudat sau firul de la DI3 (și unul rupt mai demult, dacă placa repornește în timpul unei pene). **Rețeaua e ținută departe până când DI3 spune că K2 e deschis**; nici ștergerea defectului, nici OPRIT nu schimbă asta. Blochează generatorul înainte să deschizi tabloul. Dacă K2 e deschis și doar firul e rupt, oprirea plăcii dă rețeaua înapoi |
| both contactors read closed (ambele contactoare apar închise) | K1 s-a închis, sau i s-a pierdut contactul, în timp ce era pe generator |
| generator contactor not proven open (contactorul de generator nu e dovedit deschis) | firul de la DI3 sau K2 blocat, cu consumatorii pe rețea |
| inputs not readable (intrările nu se pot citi) | placa: cipul de intrări nu răspunde. Dacă era pe generator, rețeaua poate reveni după două minute |
| grid contactor did not close (contactorul de rețea nu s-a închis) | bobina K1, siguranța ei, contactul lui R1 sau **firul de la DI2 care atinge GND**. Cu un releu de timp la bobina K1, mărește `grid_close` peste el |
| relays not reachable (releele nu răspund) | placa: cipul de relee nu răspunde, iar releele pot să fi rămas cum erau. Placa repornește singură o dată pe minut, ca să elibereze cipul. **Taie-i alimentarea** |

Câteva lucruri se spun ca **avertizare**, fără hupă și fără să oprească ceva: ultimul test nu a reușit; generatorul dă tensiune deși nu
i-a cerut nimeni (pornit cu mâna sau R3 blocat); selectorul e pe OPRIT, rețeaua e bună și K1 tot deschis; rețeaua lipsește și
pornirea automată e blocată.

- **Blocarea pornirii automate** (din MBG) nu e o blocare de siguranță. Ca să lucrezi la generator, blochează-l la generator.
- **OPRIT acționează imediat:** generatorul se oprește fără răcire.
- **Un fir de la DI3 care atinge GND** se observă abia când se închide K2. Pentru asta sunt cele două interblocaje și verificarea anuală.
- **Un R2 blocat** lasă K2 să se închidă imediat ce generatorul dă tensiune și K1 e deschis: interblocajele despart în continuare sursele,
  dar generatorul nu se mai încălzește întâi. Placa spune *generator contactor not proven open* și oprește generatorul.
- **Dacă placa rămâne fără alimentare cât e pe generator**, K2 se deschide, iar K1 îl urmează imediat ce îl lasă interblocajul, fără
  timpul mort. Cu motoare printre consumatori, pune un releu de timp cu temporizare la anclanșare în circuitul bobinei K1.
- **Nu actualiza programul plăcii cât e pe generator:** întâi oprește generatorul, iar consumatorii rămân fără tensiune până repornește.
- **Nu trimite niciodată o comandă cu „retain”:** brokerul ar păstra-o și ar da-o din nou la fiecare reconectare. În primele 10 secunde după
  conectare, placa nu primește decât oprirea unui test.
- **O rețea care vine și pleacă la câteva secunde** nu pornește generatorul: timpul de reconectare al releului de protecție o liniștește.
- **O placă ce nu mai pornește** se rescrie prin USB: nu așteaptă o actualizare, pentru că nimeni nu ar mai comanda releele.

## Dacă o modifici

`transfer.h` conține toate deciziile și nimic din ESPHome. După orice schimbare, din rădăcina depozitului:

```bash
g++ -std=c++17 -O2 -I examples/generator-transfer tests/generator_transfer/sim.cpp -o /tmp/sim && /tmp/sim 2000
```

Altă placă: schimbă pinii și locul din `generator-transfer.yaml` unde se citesc intrările și se scriu releele. `in.valid` și
`in.outputs` trebuie să spună adevărul: o intrare care nu s-a citit nu e un contact deschis, iar un releu nescris poate fi încă închis.
