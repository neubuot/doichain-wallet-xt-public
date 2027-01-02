# DOI-Wallet-iX – Benutzerhandbuch

**Version 0.9.15 (Beta)**

Multi-Chain Desktop Wallet für DOI, TRX, USDT, ETH und wDOI mit XT.com
Börsenanbindung, bis zu 10 Wallets, Transaktions-Notizen, Tageslimit und
Bedenkzeit beim Senden.

© 2026 Ottmar Neuburger, WEBanizer AG – MIT License

---

## Inhaltsverzeichnis

1. [Übersicht](#1-übersicht)
2. [Installation](#2-installation)
3. [Erster Start](#3-erster-start)
4. [Mehrere Wallets](#4-mehrere-wallets)
5. [Übersicht mit allen Guthaben](#5-übersicht-mit-allen-guthaben)
6. [Senden](#6-senden)
7. [Empfangen](#7-empfangen)
8. [Transaktionen und Notizen](#8-transaktionen-und-notizen)
9. [Börse (XT.com)](#9-börse-xtcom)
10. [Einstellungen und Sicherheit](#10-einstellungen-und-sicherheit)
11. [Sicherheit und Backup](#11-sicherheit-und-backup)
12. [Fehlerbehebung](#12-fehlerbehebung)
13. [Changelog](#13-changelog)

---

## 1. Übersicht

DOI-Wallet-iX ist eine Multi-Chain Desktop-Wallet mit folgenden Währungen:

| Coin | Netzwerk | Typ |
|------|----------|-----|
| DOI | Doichain | UTXO (Bitcoin-basiert) |
| TRX | Tron | Account-basiert |
| USDT | Tron (TRC-20) | Token |
| ETH | Ethereum | Account-basiert |
| wDOI | Ethereum (ERC-20) | Token |

Dazu: Anbindung an die Börse XT.com, bis zu 10 Wallets, Transaktions-Notizen,
Tageslimit und Bedenkzeit.

Links stehen die sechs Seiten: Übersicht, Senden, Empfangen, Transaktionen,
Börse und Einstellungen. Darunter zeigen drei Punkte die Verbindung zu DOI,
Tron und ETH (grün verbunden, rot getrennt). Oben wechseln Sie zwischen Ihren
Wallets.

**Zahlen:** Das Wallet schreibt Beträge mit Dezimalkomma und einer schmalen
Lücke als Tausendertrenner, zum Beispiel 1 250,5 DOI. Bei der Eingabe gelten
Komma und Punkt als Dezimalzeichen. Eingaben mit beiden Zeichen (1.250,50)
lehnt das Wallet ab, weil sie mehrdeutig sind.

---

## 2. Installation

### 2.1 Windows (EXE)

`DOI-Wallet-iX.exe` starten. Keine Installation nötig.

Windows SmartScreen: **„Weitere Informationen" → „Trotzdem ausführen"**

**Neu seit v0.9.7:** Das Release-Paket enthält aus Sicherheitsgründen keine
fertige `config.yaml` mehr, sondern nur die Vorlage
`config/config.example.yaml`. Beim ersten Start funktioniert das Wallet auch
ohne Config; für Exchange-Handel und höhere Tron-Limits kopieren Sie die
Vorlage zu `config/config.yaml` und tragen Ihre eigenen API-Keys ein (siehe
Abschnitt 10.1).

### 2.2 Aus Quellcode

Python 3.11+:

```
pip install -r requirements.txt
python wallet_gui.py
```

---

## 3. Erster Start

Beim ersten Start fragt das Programm, was Sie tun möchten:

- **Neues Wallet erstellen:** Passwort mit mindestens 8 Zeichen vergeben. Danach
  erscheinen 24 Seed-Wörter.
- **Mit Seed-Wörtern wiederherstellen:** 12, 18 oder 24 Wörter eingeben und ein
  neues Passwort vergeben.
- **Andere Wallet-Datei öffnen:** eine `.dat`-Datei von einem anderen Ort wählen.

Liegt neben dem Programm schon ein Wallet, fragt es direkt nach dessen Passwort.
Die Eingabetaste bestätigt jeden Schritt.

**Wichtig:** Schreiben Sie die Seed-Wörter auf Papier. Das Fenster lässt sich
erst weiterklicken, wenn Sie das bestätigt haben.

**Hinweis zur BIP-39-Passphrase:** Die Oberfläche hat kein Feld für eine
zusätzliche Passphrase („25. Wort"). Ein Seed, der mit einer solchen Passphrase
benutzt wurde, führt hier zu anderen Adressen und damit zu einem leeren Wallet.
Verwenden Sie dafür das Programm, in dem das Wallet entstanden ist.

---

## 4. Mehrere Wallets

Bis zu 10 getrennte Wallets, jedes mit eigenen Seed-Wörtern, Adressen und
Guthaben.

### 4.1 Wechseln

Die Leiste oben zeigt alle bekannten Wallets. Ein Klick wechselt, das aktive
ist hervorgehoben. Ein Schloss bedeutet: noch nicht geöffnet, beim Klick kommt
die Passwortfrage. Passen nicht alle in die Leiste, erscheinen Pfeile.

### 4.2 Wallet hinzufügen

Der Knopf „Wallet hinzufügen" oben rechts öffnet den Startdialog für ein
weiteres Wallet.

### 4.3 Umbenennen

Doppelklick oder Rechtsklick auf das Wallet (z. B. „Haupt", „Sparen").

### 4.4 Beim nächsten Start

Das Programm öffnet die zuletzt benutzten Wallets wieder und fragt je Wallet das
Passwort ab. Haben mehrere dasselbe Passwort, setzen Sie den Haken „Dasselbe
Passwort für die weiteren Wallets verwenden". Einzelne Wallets lassen sich
überspringen.

### 4.5 Dateien

Jedes Wallet ist eine eigene Datei: `wallet-1.dat`, `wallet-2.dat` und so
weiter. Liegen solche Dateien neben dem Programm, zum Beispiel nach dem Umzug auf
einen neuen PC, findet es sie selbst, ebenso eine ältere `wallet.dat`.

---

## 5. Übersicht mit allen Guthaben

Oben steht der geschätzte Gesamtwert in USDT mit den Knöpfen „Senden" und
„Empfangen", darunter jede Währung mit Guthaben, dann Ihre Adressen zum
Kopieren. „Aktualisieren" lädt alles neu.

**Wenn ein Abruf fehlschlägt:** Das Wallet zeigt dann nicht „0", sondern den
letzten bekannten Stand mit ⚠ oder „–", falls noch nie ein Wert geladen wurde.
Ein gelber Hinweis nennt die betroffene Währung. Bitte Netzwerk prüfen und
„Aktualisieren" drücken.

---

## 6. Senden

1. Währung wählen. Darunter steht das verfügbare Guthaben und welche Gebühr das
   Netzwerk verlangt.
2. Empfängeradresse eingeben oder mit „Einfügen" aus der Zwischenablage holen.
   Ob die Adresse gültig ist, sehen Sie sofort.
3. Betrag eingeben. Das Wallet zeigt den ungefähren Wert in USDT.
4. „Prüfen und senden" berechnet die Netzwerkgebühr und öffnet die Bestätigung
   mit Gebühr und vollständiger Adresse. Erst mit dem Wallet-Passwort geht die
   Sendung hinaus.

### 6.1 Sicherheits-Prüfungen beim Senden

Beim Senden werden automatisch folgende Prüfungen durchgeführt:

- **Adress-Validierung:** Prüft, ob die Adresse gültig ist. Seit v0.9.7 werden
  bei DOI ausschließlich Doichain-Adressen akzeptiert – Adressen fremder
  Netzwerke (z. B. versehentlich eingefügte Bitcoin-Adressen) werden
  abgelehnt. Das schützt vor unwiederbringlichem Geldverlust.
- **Gesperrte Empfänger (seit v0.9.15):** Die Nulladresse und die Verträge von
  wDOI und USDT selbst nimmt das Wallet nicht an, dort wäre das Geld verloren.
  Dasselbe gilt für DOI-Adressen neuerer Art (`dc1p…`), die das Netz noch nicht
  schützt. Ist der Empfänger ein anderer Vertrag, erscheint ein Hinweis.
- **Gebühr vor dem Senden (seit v0.9.15):** Die Bestätigung zeigt die Gebühr und
  die Obergrenze. Ist sie ungewöhnlich hoch, fragt das Wallet vorher nach.
  Steigt sie bis zum Senden über die Obergrenze, geht nichts hinaus.
- **Eigene Prüfung der Eingänge (DOI, seit v0.9.15):** Das Wallet rechnet die
  Beträge, die es ausgibt, selbst nach und verlässt sich nicht auf den Server.
- **Saldo-Prüfung:** Prüft, ob genügend Guthaben vorhanden ist.
- **Vollständige Adresse (seit v0.9.11):** Bestätigung und Bedenkzeit zeigen
  die ganze Empfängeradresse in Viererblöcken. Bitte vollständig vergleichen.
- **Tageslimit:** Warnung, falls das EUR-Tageslimit überschritten wird.
  Seit v0.9.7 wird das Limit nur noch durch tatsächlich erfolgreiche
  Transaktionen verbraucht – abgebrochene oder fehlgeschlagene Sendungen
  zählen nicht mehr. Sendungen ohne Bestätigung vom Netz zählen mit.
- **Passwort-Bestätigung:** Das Passwort muss zum geöffneten Wallet gehören. Ein
  falsches führt zu „Falsches Passwort".
- **Bedenkzeit:** Countdown mit Abbruch-Möglichkeit (falls eingeschaltet).
- **Keine Doppelsendung:** Solange eine Sendung läuft, startet keine zweite.
- **Transaktions-Verifikation (Tron, seit v0.9.7):** Vor dem Signieren wird
  lokal verifiziert, dass die vom Netzwerk vorbereitete Transaktion exakt dem
  gewünschten Empfänger und Betrag entspricht. Manipulierte Server-Antworten
  werden erkannt und abgelehnt.

### 6.2 Fehlermeldungen

Schlägt eine Transaktion fehl, erscheint seit v0.9.7 immer eine sichtbare
Fehlermeldung mit der Ursache (z. B. Netzwerkfehler, Rate-Limit). Es gibt
keine falschen Erfolgsmeldungen mehr: „Gesendet" erscheint nur, wenn die
Transaktion tatsächlich an das Netzwerk übergeben wurde. Danach lässt sich die
Transaktions-ID kopieren, und die Felder sind wieder leer.

**„Keine Bestätigung vom Netz" (seit v0.9.15):** Die Verbindung brach ab, nachdem
die Sendung unterwegs war. Sie kann angekommen sein. Bitte nicht noch einmal
senden, sondern die Transaktionsliste prüfen. Die Transaktions-ID lässt sich
kopieren, und das Tageslimit zählt die Sendung mit.

Bei TronGrid-Rate-Limits (Fehler 429) versucht das Wallet den Versand
automatisch bis zu dreimal erneut. Tritt der Fehler dauerhaft auf, hilft ein
kostenloser TronGrid-API-Key (siehe Abschnitt 10.1).

---

## 7. Empfangen

Währung wählen, dann erscheint die passende Adresse mit QR-Code und einem
Hinweis, was an diese Adresse gesendet werden darf. „Adresse kopieren" legt sie
in die Zwischenablage. USDT kommen nur über das Netzwerk Tron (TRC-20) an.

Bei DOI bleibt die Adresse stehen, bis darauf etwas eingegangen ist, dann
erscheint eine neue. „Neue Adresse" erzeugt jederzeit eine weitere. Das schützt
die Privatsphäre. Alle früheren Adressen bleiben dauerhaft gültig.

---

## 8. Transaktionen und Notizen

Die Liste zeigt alle Eingänge und Ausgänge, nach Tagen geordnet. Oben filtern
Sie nach Währung. Solange die Seite offen ist, aktualisiert sie sich alle 60
Sekunden. Ein Klick auf eine Zeile öffnet die Einzelheiten.

Seit v0.9.8 werden je Währung bis zu 200 Einträge geladen (vorher 20, dadurch
fehlten ältere Buchungen). Schlägt der Abruf einer Chain fehl, erscheint oben
ein gelber Hinweis „Liste unvollständig" statt einer stillschweigend gekürzten
Liste. Die vollständige Historie liefert der Export (Abschnitt 8.4).

### 8.1 Bestätigungen

Jede Zeile zeigt den Stand: „Wartet auf Bestätigung" (gelb), die Zahl der
Bestätigungen oder „Bestätigt". Wartende Transaktionen stehen oben.

Eine gescheiterte ETH- oder wDOI-Sendung bleibt als „gescheitert" in der Liste
stehen, und das Wallet meldet sie einmal. Fehlt der Betrag einer DOI-Buchung, weil
der Server nicht antwortet, steht dort „–", und oben erscheint „Liste
unvollständig".

Eine noch wartende ETH- oder wDOI-Sendung fehlt nach einem Neustart des Wallets,
bis sie bestätigt ist.

Eine Überweisung nie ein zweites Mal senden, nur weil sie in der Liste fehlt.
Prüfen Sie zuerst die Transaktions-ID in einem Block-Explorer.

### 8.2 Einzelheiten und Notizen

Ein Klick auf eine Transaktion zeigt Betrag, Zeit, Adressen, Block und die
Transaktions-ID. Dort schreiben Sie auch eine eigene Notiz, zum Beispiel
„Bezahlung für Website". Sie erscheint in der Liste, bleibt nach einem Neustart
erhalten und liegt nur auf diesem PC (`tx_notes.json`).

### 8.3 Transaktions-ID kopieren

Adressen und Transaktions-ID lassen sich in den Einzelheiten kopieren, zum
Beispiel für einen Block-Explorer.

### 8.4 Export als CSV oder Excel (seit v0.9.8)

Der Knopf „Export" oben rechts auf der Transaktions-Seite exportiert die
Transaktionen je Wallet und je Währung, zum Beispiel für die Buchhaltung.

Im Dialog wählen Sie:

- **Wallets:** ein oder mehrere geöffnete Wallets (vorausgewählt ist das
  aktive, „Alle auswählen" nimmt alle geöffneten).
- **Währungen:** DOI, TRX, USDT, ETH, wDOI (beliebig kombinierbar).
- **Format:** CSV (Semikolon-getrennt, Dezimalkomma, UTF-8 mit BOM, öffnet
  sich in deutschem Excel per Doppelklick) oder Excel-Arbeitsmappe (.xlsx).
- **Umfang:** „Alle Transaktionen neu laden" lädt die komplette
  Historie aller Seiten (empfohlen, dauert je nach Wallet länger). Ohne
  Haken wird die zuletzt angezeigte Liste exportiert (maximal 200 Einträge je
  Währung).

Ergebnis:

- **CSV:** je Wallet und Währung eine Datei
  `Transaktionen_<Wallet>_<Währung>_<Datum>.csv` im gewählten Ordner, bei
  mehreren Wallets oder Währungen zusätzlich `Transaktionen_Alle-Wallets_Gesamt_<Datum>.csv`.
- **Excel:** eine Arbeitsmappe mit einem Blatt je Wallet und Währung plus
  einem Blatt „Gesamt".

Spalten: Datum, Zeit, Wallet, Währung, Richtung (Eingang/Ausgang), Betrag,
Betrag_signiert (Ausgänge negativ), Von, An, Block, Status
(Bestätigt/Unbestätigt), TX-Hash, Notiz (Ihre Transaktions-Notiz).

Hinweis: Transaktionen, deren Betrag nicht ermittelt werden konnte, erscheinen
mit Richtung „Unbekannt" und Betrag 0. Ist der Abruf einer Chain
fehlgeschlagen, meldet das Ergebnisfenster „unvollständig".

---

## 9. Börse (XT.com)

Kurs, Orderbuch und Preisrechner sehen Sie ohne Konto. Zum Handeln brauchen Sie
ein Konto bei XT.com und dessen API-Schlüssel, den Sie unter „Einstellungen"
eintragen. Erst dann erscheinen Order-Formular, offene Orders und Guthaben.

- **Order:** Kaufen oder Verkaufen, Limit oder Markt, Menge und Preis. Der
  Gesamtwert rechnet sich beim Tippen mit. Vor dem Absenden zeigt das Wallet
  alle Angaben und verlangt das Wallet-Passwort. Kaufen geht nur mit Limit.
- **Offene Orders:** „Alle stornieren" fragt vorher nach.
- **Preisrechner:** zeigt den Durchschnittspreis, den eine Menge beim aktuellen
  Orderbuch wirklich kosten oder bringen würde.

**Empfehlung:** Erstellen Sie den XT.com-API-Key ohne Auszahlungs-Berechtigung
(Withdrawal) und mit IP-Whitelist – das Wallet benötigt nur Trading-Rechte.

---

## 10. Einstellungen und Sicherheit

### 10.1 API-Schlüssel

Freiwillig. TronGrid- und XT.com-Schlüssel eintragen und „Schlüssel speichern"
drücken.

- **TronGrid-API-Key (empfohlen):** Ohne Key sind Tron-Anfragen stark
  limitiert; es kann zu „429 Too Many Requests"-Fehlern kommen. Ein
  kostenloser Key ist auf <https://www.trongrid.io> erhältlich (Account →
  API Keys).

Die Keys werden in `config/config.yaml` gespeichert. Diese Datei wird niemals
mit dem Programm ausgeliefert und sollte nicht weitergegeben werden. Das
XT.com-API-Secret steht darin seit v0.9.15 verschlüsselt, lesbar nur mit Ihrem
Windows-Konto auf diesem PC. Nach einem Umzug geben Sie es neu ein.

Lässt sich die Datei nicht lesen, etwa wegen eines Tippfehlers, meldet das Wallet
das beim Start und verändert sie nicht. Bis zur Korrektur sind Tageslimit,
Bedenkzeit und API-Schlüssel nicht aktiv.

### 10.2 Sicherheits-Einstellungen

**Tageslimit (EUR):**
Legen Sie ein tägliches Sendelimit fest. Bei Überschreitung erscheint eine
Warnung mit dem heutigen Gesamtbetrag. Sie können trotzdem senden, müssen
aber ausdrücklich bestätigen. Wert 0 = kein Limit. Nur erfolgreich gesendete
Transaktionen zählen gegen das Limit, auch solche ohne Bestätigung vom Netz. Ist der DOI-Kurs nicht geladen, warnt das
Wallet, weil es den Wert nicht berechnen kann (seit v0.9.11). Ist der Kurs
älter als einen Tag, rechnet das Limit trotzdem damit und nennt das Datum.

**Bedenkzeit (Sekunden):**
Wählen Sie 10, 30 oder 60 Sekunden. Nach dem Bestätigen einer Transaktion
läuft ein Countdown. Solange können Sie mit „Abbrechen, nicht senden"
stoppen. Erst nach Ablauf wird gesendet.
Wert 0 = sofortiges Senden.

### 10.3 Wallet-Diagnose

**Tiefensuche (seit v0.9.9):** Der Knopf „Tiefensuche starten" im Diagnose-Fenster durchsucht beide
Adressketten mit einer Lücke von 300 Adressen und findet Guthaben auf hohen
Indizes, zum Beispiel aus Wallets, die mit v0.9.5 bis v0.9.8 benutzt wurden.
Die Suche dauert je nach Server ein bis zwei Minuten, danach werden Salden
und Transaktionsliste neu geladen und die Zustandsdatei gespeichert. Die
Diagnose zeigt außerdem den nächsten freien und den letzten benutzten Index
je Kette.

„Wallet-Diagnose" zeigt technische Einzelheiten: Bekannte Adressen,
ElectrumX-Status, Balancen pro Adresse, Tron/ETH-Status. Nützlich für die
Fehlerbehebung. Die Diagnose läuft seit v0.9.7 im Hintergrund – die Oberfläche
bleibt dabei bedienbar.

### 10.4 Seed-Wörter anzeigen

Zeigt die Seed-Wörter nach Eingabe des Passworts.

---

## 11. Sicherheit und Backup

- **Seed-Phrase:** Offline auf Papier aufbewahren. Bei mehreren Wallets hat
  jedes eine eigene Seed-Phrase.
- **Wallet-Dateien:** Regelmäßig alle `.dat`-Dateien sichern. Verschlüsselung:
  AES-256-GCM mit scrypt-Schlüsselableitung. Auf einem gemeinsam benutzten PC
  können andere Benutzer die Dateien unter Umständen kopieren, deshalb ist ein
  langes Passwort wichtig.
- **API-Keys:** In `config/config.yaml` ist nur das XT.com-API-Secret
  verschlüsselt, die übrigen Schlüssel sind lesbar. Nicht weitergeben.

**WARNUNG:** Beta-Software. Nur kleine Beträge!

---

## 12. Fehlerbehebung

| Problem | Lösung |
|---------|--------|
| Wallet startet nicht | Keine andere Instanz laufen lassen. |
| Salden zeigen 0 | „Aktualisieren" klicken. Punkte unten links prüfen. Wallet-Diagnose nutzen. Seit v0.9.8 bleibt bei Netzwerkfehlern der letzte bekannte Saldo mit ⚠ stehen, und eine gelbe Hinweiszeile nennt die betroffene Währung. |
| Guthaben fehlt nach Neuinstallation oder neuer Zustandsdatei, obwohl der Seed stimmt | Fehler in v0.9.5 bis v0.9.8: Neue Adressen wurden ab Index 50 vergeben, eine frische Adresssuche hörte nach 50 leeren Adressen auf und sah sie nie. Seit v0.9.9 sucht das Wallet automatisch weiter. Falls trotzdem etwas fehlt: Einstellungen, Wallet-Diagnose, „Tiefensuche starten". |
| „Wallet-Fehler: Language not detected" | Betraf v0.9.7 und älter: Die EXE entpackt sich in einen temporären Ordner, den Windows (Speicheroptimierung, Datenträgerbereinigung) oder ein Virenscanner bei tagelang laufender App aufräumen kann. Danach fehlt die BIP-39-Wortliste, und weitere Wallets lassen sich nicht öffnen. Sofortlösung: Wallet beenden und neu starten. Seit v0.9.8 ist die Wortliste fest in das Programm eingebettet, der Fehler kann nicht mehr auftreten. |
| Salden oder Transaktionen fehlen nur bei manchen Wallets | Bei vielen gleichzeitig geladenen Wallets bricht der ElectrumX-Server einzelne Abfragen ab. Seit v0.9.8 wird das als ⚠ bzw. „Liste unvollständig" angezeigt. Der Knopf zum Neuladen im jeweiligen Wallet wiederholt den Abruf. |
| Der Punkt bei ETH ist rot | Internetverbindung prüfen. ETH benötigt RPC-Verbindung. Bei älteren EXE-Builds: auf v0.9.7 aktualisieren (Bundling-Fehler behoben). |
| „429 Too Many Requests" (Tron) | TronGrid-Rate-Limit. Das Wallet versucht es automatisch erneut. Dauerhaft: kostenlosen API-Key auf trongrid.io erstellen und unter Einstellungen eintragen. |
| „Falsches Passwort" beim Senden | Das Wallet-Passwort wurde falsch eingegeben (wird seit v0.9.7 wirklich geprüft). |
| „Passphrase oder Wallet-Daten stimmen nicht überein" | Die Datei gehört zu einem Wallet mit BIP-39-Passphrase oder ist beschädigt. Die Oberfläche hat kein Feld für eine Passphrase (Abschnitt 3). |
| Die Börse zeigt keine Daten | API-Keys unter Einstellungen prüfen. Fehlermeldungen enthalten seit v0.9.7 die konkrete Ursache der Exchange-API. |
| Transaktion fehlgeschlagen | Genügend Guthaben plus Gebühren vorhanden? Fehlermeldung beachten – sie nennt die Ursache. |
| Windows SmartScreen | „Weitere Informationen" → „Trotzdem ausführen". |
| Charmap-Fehler beim Öffnen | `wallet.dat` umbenennen, Wallet per Seed wiederherstellen. |

---

## 13. Changelog

### v0.9.15 – Sicherer senden

Ergebnis einer vollständigen Prüfung des Programms. Ein Update wird empfohlen.

- **Senden (wichtig):** DOI-, TRX- und USDT-Sendungen werden vor der Unterschrift
  strenger geprüft. Antworten der Server werden nachgerechnet, nicht geglaubt.
- **Keine doppelte Zahlung:** Bricht die Verbindung beim Senden ab, sagt das
  Wallet, dass die Sendung angekommen sein kann, und schickt sie nicht ein zweites
  Mal. Das gilt auch für Orders bei XT.com.
- **Gebühr vor dem Senden**, mit Obergrenze und Rückfrage bei ungewöhnlich hohen
  Gebühren.
- Empfänger, bei denen Geld sicher verloren wäre, werden abgelehnt.
- DOI-Sendungen benutzen zuerst bestätigtes Guthaben und nie fremde unbestätigte
  Eingänge.
- **Guthaben finden:** Nach dem Wiederherstellen aus Seed-Wörtern läuft die
  Tiefensuche von selbst im Hintergrund. Eine abgebrochene Suche wird nachgeholt.
- **Empfangen:** Die DOI-Adresse wechselt erst, wenn etwas eingegangen ist.
- **Transaktionen:** Gescheiterte ETH- und wDOI-Sendungen bleiben sichtbar. Fehlt
  ein Betrag, steht dort „–" statt einer falschen Zahl. Der Export lässt keine
  Buchungen mehr weg, die sich nur im Ereignis unterscheiden.
- **Börse:** Alte Kurse sind mit Datum gekennzeichnet und zählen nicht zum
  Gesamtwert. „Alle stornieren" prüft, ob wirklich alles storniert ist.
- **Einstellungen:** Mit dem Windows-Editor gespeicherte Dateien werden gelesen.
  Eine unlesbare Datei wird gemeldet und nie überschrieben. Das XT.com-API-Secret
  wird verschlüsselt abgelegt.
- Kein Speichern über eine fremde Wallet-Datei, auch nicht in der Konsole.
- Beim schnellen Wechsel zwischen Wallets gehen keine frischen Salden verloren.
- Die Seiten Börse und Einstellungen bauen sich schneller auf.
- Aktuelle Bibliotheken, der EXE-Bau ist auf geprüfte Versionen festgelegt.
- Neue Tests (`tests/test_v0915_*.py`).

### v0.9.14 – Neue wDOI- und ETH-Buchungen erscheinen sofort

- **FIX Transaktionsliste (wichtig):** Neue wDOI- und ETH-Buchungen fehlten lange
  in der Liste, auch nach dem Neuladen. Der Abfragedienst lieferte eine
  zwischengespeicherte, veraltete Antwort. Betroffen sind v0.9.11 bis v0.9.13,
  die Überweisungen selbst waren nie betroffen.
- Eine eigene ETH- oder wDOI-Sendung steht sofort als „Wartet auf Bestätigung" in
  der Liste, auch bevor sie in einem Block steht. Das gilt, solange das Wallet
  offen ist: Nach einem Neustart erscheint sie wieder, sobald sie bestätigt ist.
- **FIX Bestätigungen:** Bei neuen wDOI- und ETH-Buchungen blieb die Zahl der
  Bestätigungen auf 1 stehen.
- Die Transaktions-ID von ETH- und wDOI-Sendungen wird vollständig mit `0x`
  angezeigt und kopiert.
- Neue Tests (`tests/test_v0914.py`).

### v0.9.13 – Neue Oberfläche, deutlich schneller

- **NEU: Oberfläche von Grund auf überarbeitet.** Klare Übersicht mit Gesamtwert,
  einheitliche Knöpfe und Symbole, kurze Erklärungen dort, wo man sie braucht,
  eigenes Programmsymbol.
- **Einfacher bedienen:** Adresse und Betrag werden schon beim Tippen geprüft,
  Transaktionen öffnen sich mit einem Klick samt Notiz, die Börse zeigt das
  Order-Formular erst mit hinterlegtem API-Schlüssel, ein gemeinsames Passwort
  öffnet mehrere Wallets.
- **Schneller:** Das Fenster erscheint nach rund 2 statt 5 Sekunden, ein Wallet
  öffnet sich in etwa der halben Zeit, die Transaktionsliste ist sofort da,
  auch mit Tausenden Einträgen.
- Beträge mit Dezimalkomma. Mehrdeutige Eingaben wie 1.250,50 werden abgelehnt,
  statt falsch gelesen zu werden.
- Während einer laufenden Sendung startet keine zweite.
- Wallet-Dateien neben dem Programm werden auch ohne `tab_config.json` gefunden,
  zum Beispiel nach dem Umzug auf einen neuen PC.
- **FIX Fenster:** Auf Bildschirmen mit hoher Skalierung waren Dialoge
  abgeschnitten. Ein Dialog oder das Hauptfenster konnte unsichtbar bleiben.
- **FIX Export:** Nach einem Wechsel des Wallets während des Ladens konnte der
  Export ohne vollständiges Neuladen eine unfertige Liste enthalten.
- Neue Tests (`tests/test_v0913.py`).

### v0.9.12 – Netzübliche Gebühr beim DOI-Versand

- **FIX DOI-Gebühr (wichtig):** Das Wallet zahlte 10 Satoshi je Byte, normale
  Doichain-Knoten geben Transaktionen aber erst ab 100 Satoshi je Byte weiter.
  Sendungen konnten deshalb lange unbestätigt bleiben. Eine übliche Sendung
  kostet jetzt rund 0,0002 DOI statt 0,00002 DOI.
- **FIX Link:** Der GitHub-Link in Einstellungen und Diagnose führte ins Leere.
- Neue Tests: Signaturen aller Währungen und der Orders werden unabhängig
  nachgerechnet (`tests/test_senden.py`), der DOI-Versand läuft gegen einen
  echten Doichain-Knoten im abgeschotteten Testnetz (`tools/regtest_versand.py`).

### v0.9.11 – Sicherheit beim Senden und Handeln

- **SICHERHEIT:** Bestätigung und Undo-Timer zeigen die vollständige
  Empfängeradresse, vorher nur Anfang und Ende.
- **SICHERHEIT:** Orders an XT.com gehen erst nach Anzeige aller Angaben und
  Eingabe des Wallet-Passworts hinaus, vorher sofort.
- **FIX Tageslimit:** Ohne geladenen DOI-Kurs wurde jeder Betrag mit 0 EUR
  gerechnet. Jetzt erscheint eine Warnung.
- Order-Mengen und -Preise müssen größer als 0 sein, Market-Käufe werden mit
  einem klaren Hinweis abgelehnt.
- Neue Regressionstests (`tests/test_v0911.py`, 8 Tests).

### v0.9.10 – Transaktionsliste repariert

- **FIX Transaktionsliste (kritisch):** Eine hängende wDOI-Abfrage hielt alle
  Währungen auf, die Liste blieb leer. Jede Währung erscheint jetzt, sobald sie
  geladen ist, DOI zuerst. Vorhandene Einträge bleiben beim Aktualisieren stehen.
- ETH- und wDOI-Buchungen kommen von Routescan statt Blockscout. Der Dienst
  sieht dabei die Ethereum-Adresse des Wallets.
- **FIX Einstellungen:** Die EXE speichert `config/config.yaml` neben der EXE.
  Vorher gingen API-Keys beim Beenden verloren.
- **FIX Wallet-Dateien:** Neu erstellte und wiederhergestellte Wallets bekommen
  einen freien Dateinamen und überschreiben keine vorhandene Datei.
- **FIX Senden (DOI):** Vom Netzwerk abgelehnte Transaktionen werden als Fehler
  gemeldet, nicht mehr als gesendet.
- FIX USDT-Beträge bis 0,1 USDT (viel zu hoch angezeigt) und Status
  „Unbestätigt" bei bestätigten USDT-Transaktionen.
- Nach einem Abbruch verbindet sich das Wallet selbst wieder mit ElectrumX.
- Schaltfläche „Weitere anzeigen" bei mehr als 50 Einträgen.
- Neue Regressionstests (`tests/test_history.py`, 19 Tests).

### v0.9.9 – Adresssuche repariert

- **FIX Adresssuche (kritisch):** Seit v0.9.5 setzte das Wallet nach jeder
  Adresssuche den nächsten freien Index auf „letzter benutzter plus 51" statt
  „plus 1". Wechselgeld und neu ausgegebene Empfangsadressen lagen dadurch ab
  Index 50. Nach einer Neuinstallation oder verlorener Zustandsdatei brach die
  Suche nach 50 leeren Adressen ab und zeigte diese Guthaben nicht an. Die
  Coins waren nie in Gefahr, nur unsichtbar.
- Die Adresssuche prüft jetzt mindestens bis zum gespeicherten Index plus
  Lücke, und ohne Zustandsdatei automatisch mit einer Lücke von 120.
- Aufgeblähte Indizes aus alten Zustandsdateien werden auf den korrekten
  Wert zurückgesetzt, sobald die Suche die Adressen darüber als leer bestätigt hat.
- NEU: „Tiefensuche (Gap 300)" in der Wallet-Diagnose, dazu Anzeige der Indizes.
- Saldo- und Listen-Abfragen fragen nur noch Adressen mit Historie und das
  normale Fenster ab, nicht mehr jede jemals gescannte Adresse.
- Zustandsdatei wird nach jeder Adresssuche gespeichert.
- Neue Regressionstests (`tests/test_v099.py`, 8 Tests).

### v0.9.8 – Anzeige-Fixes und Export

- **NEU: Export der Transaktionen** je Wallet und Währung als CSV
  (Excel-kompatibel) oder Excel-Arbeitsmappe, wahlweise mit vollständigem
  Nachladen aller Seiten (Abschnitt 8.4)
- **FIX „Language not detected":** BIP-39-Wortliste fest eingebettet, keine
  Abhängigkeit mehr vom temporären Entpackordner der EXE. Betraf das Öffnen
  weiterer Wallets bei länger laufender Anwendung.
- **FIX Saldo-Anzeige:** Nach einem Netzwerkfehler wurde 0 statt des bekannten
  Saldos angezeigt (Dashboard 0 DOI, Info-Dialog korrekter Wert). Jetzt bleibt
  der letzte bekannte Stand mit ⚠ stehen, nie geladene Werte zeigen „–", und
  eine Hinweiszeile nennt die betroffene Währung. Bei Verbindungsverlust wird
  nicht mehr für jede Adresse einzeln in den Timeout gelaufen.
- **FIX Transaktionsliste:** TRX, USDT und wDOI luden nur 20 Einträge (jetzt
  200, Export: alle). Fehlgeschlagene Abrufe werden als „Liste unvollständig"
  gekennzeichnet statt eine gekürzte Liste als komplett zu zeigen.
- **SICHERHEIT:** ETH-Adressableitung nutzt die eingebettete Wortliste und
  eth-accounts BIP-32-Ableitung direkt (Ergebnis bitidentisch, per
  Testvektor abgesichert). Fehlermeldungen von eth-account, die die Seed-Wörter
  im Klartext enthalten konnten, gelangen nicht mehr in Dialoge oder Logs.
- CA-Zertifikatsbündel wird beim Start in `%LOCALAPPDATA%\DOI-Wallet-iX`
  gesichert, damit HTTPS-Abfragen auch nach einer Temp-Bereinigung
  funktionieren; Info-Dialog zeigt einen Ressourcen-Check.
- Neue Regressionstests (`tests/test_v098.py`, 16 Tests)

### v0.9.7 – Security- und Bugfix-Release

- **SICHERHEIT:** Passwort-Bestätigung beim Senden prüft das Passwort jetzt
  wirklich gegen die verschlüsselte Wallet-Datei
- **SICHERHEIT:** Tron-Transaktionen werden vor dem Signieren lokal
  verifiziert (Schutz vor manipulierten Server-Antworten)
- **SICHERHEIT:** DOI-Versand nur noch an gültige Doichain-Adressen
  (Bitcoin-/Fremdadressen werden abgelehnt)
- **SICHERHEIT:** Release-Paket enthält keine API-Keys mehr
  (`config.example.yaml` statt `config.yaml`)
- BIP-39-Passphrase wird beim Laden unterstützt und verifiziert
- Fehlgeschlagene Transaktionen zeigen sichtbare Fehlermeldungen; keine
  falschen Erfolgsmeldungen mehr
- Tageslimit wird nur durch erfolgreiche Sendungen verbraucht
- Automatischer Retry bei TronGrid-Rate-Limit (429)
- Exakte Betragsrundung bei TRX/USDT; präzisere DOI-Gebührenberechnung
- ETH-Adressableitung korrigiert (fehlerhafter Fallback entfernt);
  ETH funktioniert wieder in der EXE
- Netzwerkfehler werden nicht mehr als Saldo 0 angezeigt
- Stabilität: Tab-Wechsel während Hintergrund-Updates, sauberes Beenden,
  robusteres Build-Skript

### v0.9.6

- Mempool-Anzeige-Fix, ElectrumX-Socket-Guard
- TX-Hash klickbar (Kopieren in Zwischenablage)
- Auto-Refresh der Transaktionsliste (60 s)
- Neue DOI-Empfangsadresse pro Aufruf der Empfangen-Seite
- Block-Höhen-Fix, Verbesserungen beim Slot-Wechsel

### v0.9.5

- Optische Auffrischung (Farben, Eckenradien)
- Robustheitsfixes ElectrumX/DOI

### v0.9.4

- NEU: Transaktions-Notizen – persönliche Anmerkungen pro Transaktion
- NEU: Tageslimit in EUR – Schutz vor versehentlich hohen Überweisungen
- NEU: Undo-Timer – Transaktion innerhalb von Sekunden abbrechen
- NEU: Bestätigungs-Anzeige in der Transaktionsliste
- NEU: Wallet-Diagnose-Button unter Einstellungen
- NEU: Beenden-Button in der Sidebar

### v0.9.3

- Multi-Wallet-Tabs (bis zu 10 Wallets)
- Auto-Reload beim Start
- Tab-Umbenennung per Doppelklick
- ETH-Verbindung gefixt (EXE-Seed-Problem gelöst)
- wDOI-Transaktionshistorie via Blockscout API
- Seed-Wiederherstellung gefixt
- Abwärtskompatibel mit bestehender `wallet.dat`

---

© 2026 Ottmar Neuburger, WEBanizer AG – MIT License
