# DOI-Wallet-iX – Installationsanleitung

**Version 0.9.15 (Beta)**

Schritt für Schritt für Einsteiger

© 2026 Ottmar Neuburger, WEBanizer AG – Open Source, MIT License

---

## Was ist DOI-Wallet-iX?

DOI-Wallet-iX ist eine Desktop-Anwendung zur Verwaltung von Kryptowährungen.
Mit dem Wallet können Sie folgende digitale Währungen sicher aufbewahren,
empfangen und versenden:

| Coin | Beschreibung |
|------|--------------|
| DOI (Doichain) | Die Haupt-Kryptowährung des Doichain-Netzwerks |
| TRX (Tron) | Eine weit verbreitete Kryptowährung |
| USDT (Tether) | Ein Stablecoin, der an den US-Dollar gekoppelt ist |
| ETH (Ethereum) | Die zweitgrößte Kryptowährung der Welt |
| wDOI (Wrapped DOI) | DOI als Token auf der Ethereum-Blockchain |

**Neu in v0.9.15:**

- Strengere Prüfung vor jeder Sendung, Gebühr steht vorher fest
- Kein doppeltes Senden, wenn die Verbindung abbricht
- Guthaben wird nach dem Wiederherstellen von selbst vollständig gesucht

**Neu in v0.9.14:**

- Neue wDOI- und ETH-Buchungen erscheinen sofort in der Transaktionsliste

**Neu in v0.9.13:**

- Neue, übersichtliche Oberfläche mit kurzen Erklärungen
- Schnellerer Start, Wallets und Transaktionsliste öffnen sich deutlich schneller
- Adresse und Betrag werden schon beim Tippen geprüft

**Neu in v0.9.12:**

- DOI-Sendungen zahlen die im Netz übliche Gebühr (rund 0,0002 DOI) und
  bleiben nicht mehr unbestätigt hängen
- Der GitHub-Link im Programm führt wieder zur richtigen Seite

**Neu in v0.9.11:**

- Vor dem Senden wird die vollständige Empfängeradresse angezeigt
- Börsen-Orders brauchen eine Bestätigung mit dem Wallet-Passwort
- Warnung, wenn das Tageslimit mangels Kurs nicht geprüft werden kann

**Neu in v0.9.10:**

- Transaktionsliste repariert: Jede Währung erscheint, sobald sie geladen ist
- Einstellungen und API-Keys bleiben nach dem Beenden erhalten
- Neue und wiederhergestellte Wallets überschreiben keine vorhandene Datei

**Neu in v0.9.9:**

- Adresssuche repariert: Guthaben, das nach einer Neuinstallation fehlte,
  wird wieder gefunden (Fehler seit v0.9.5, Coins waren nie in Gefahr)
- „Tiefensuche" in der Wallet-Diagnose

**Neu in v0.9.8:**

- Export aller Transaktionen je Wallet und Währung als CSV oder Excel
  (Transaktions-Seite, Button „⬇ Export")
- Fehler „Language not detected" beim Öffnen weiterer Wallets behoben
- Salden werden nach Netzwerkfehlern nicht mehr fälschlich als 0 angezeigt,
  Transaktionslisten laden bis zu 200 Einträge und melden unvollständige Abrufe

**Highlights in v0.9.7:**

- Umfassendes Sicherheits-Update: echte Passwort-Prüfung beim Senden,
  Verifikation von Tron-Transaktionen vor dem Signieren, strikte
  Adressvalidierung (Schutz vor Versand an fremde Netzwerke)
- Klare Fehlermeldungen statt falscher Erfolgsmeldungen
- Automatischer Wiederholungsversuch bei Tron-Rate-Limits
- Bis zu 10 separate Wallets in Tabs verwalten
- Transaktions-Notizen (persönliche Anmerkungen zu jeder TX)
- Tageslimit in EUR (Schutz vor versehentlich hohen Überweisungen)
- Undo-Timer (Transaktion innerhalb von Sekunden abbrechen)
- Bestätigungs-Anzeige bei Transaktionen

> ⚠️ **WARNUNG – Beta-Version:** Bitte verwenden Sie nur kleine Beträge!

---

## Systemvoraussetzungen

| Anforderung | Details |
|-------------|---------|
| Betriebssystem | Windows 10 oder Windows 11 |
| Architektur | 64-Bit (x64) |
| Festplatte | ca. 150 MB freier Speicherplatz |
| Internet | Aktive Internetverbindung erforderlich |
| Zusatzsoftware | Keine – alles ist in der EXE enthalten! |

---

## Installation in 3 Schritten

### 1. ZIP-Datei entpacken

Klicken Sie mit der rechten Maustaste auf die heruntergeladene ZIP-Datei.
Wählen Sie „Alle extrahieren…" und wählen Sie einen Zielordner (z. B.
Desktop).

### 2. Programm starten

Öffnen Sie den entpackten Ordner und doppelklicken Sie auf
`DOI-Wallet-iX.exe`. Beim ersten Start erscheint möglicherweise eine
Windows-Sicherheitswarnung (siehe unten).

### 3. Wallet einrichten

Beim ersten Start können Sie ein neues Wallet erstellen oder ein bestehendes
wiederherstellen. Vergeben Sie ein sicheres Passwort. **Notieren Sie sich
Ihre Seed-Phrase (24 Wörter) auf Papier!**

---

## Windows-Sicherheitswarnung

Beim ersten Start zeigt Windows möglicherweise eine blaue Warnung. Das ist
normal.

1. Klicken Sie auf **„Weitere Informationen"**
2. Klicken Sie auf **„Trotzdem ausführen"**

---

## API-Keys einrichten (optional, empfohlen)

**Neu seit v0.9.7:** Aus Sicherheitsgründen enthält das Paket keine fertige
Konfigurationsdatei mit Keys mehr, sondern nur die Vorlage
`config/config.example.yaml`.

Das Wallet funktioniert auch ohne API-Keys. Für den Exchange-Handel und
zuverlässige Tron-Transaktionen empfehlen wir:

1. Kopieren Sie `config/config.example.yaml` zu `config/config.yaml`
   (im selben Ordner).
2. **TronGrid-Key (kostenlos, empfohlen):** Auf <https://www.trongrid.io>
   registrieren, API-Key erstellen und in `config.yaml` unter
   `tron: api_key:` eintragen. Ohne Key kann es bei Tron/USDT zu
   „Rate-Limit"-Fehlern kommen.
3. **XT.com-Keys (nur für Exchange-Handel):** API-Key auf XT.com erstellen –
   am besten **ohne** Auszahlungs-Berechtigung und mit IP-Whitelist – und
   unter `xt_com:` eintragen.

Alternativ können die Keys in den **Einstellungen** der App eingegeben werden.

> Die `config.yaml` enthält Ihre Keys. Nur das XT.com-API-Secret ist
> verschlüsselt. Geben Sie diese Datei niemals weiter.

---

## Mehrere Wallets

Sie können bis zu 10 getrennte Wallets verwalten. Jedes hat eigene Seed-Wörter
und eigene Adressen.

- **„Wallet hinzufügen" oben rechts:** weiteres Wallet erstellen oder öffnen
- **Klick auf ein Wallet:** dorthin wechseln
- **Doppelklick auf ein Wallet:** umbenennen
- **Nächster Start:** Die zuletzt geöffneten Wallets werden wieder geöffnet, auf
  Wunsch mit einem gemeinsamen Passwort

---

## Sicherheits-Features

Unter **Einstellungen** konfigurierbar:

### Tageslimit (EUR)

Legen Sie ein tägliches Sendelimit in EUR fest (z. B. 100 EUR). Wenn eine
Transaktion das Limit überschreitet, erscheint eine Warnung. Sie können
trotzdem senden, müssen aber ausdrücklich bestätigen. Setzen Sie den Wert auf
0, um das Limit zu deaktivieren. Seit v0.9.7 zählen nur erfolgreich gesendete
Transaktionen gegen das Limit, auch solche ohne Bestätigung vom Netz.

### Bedenkzeit

Stellen Sie ein, wie viele Sekunden Sie nach dem Bestätigen Zeit haben, eine
Sendung abzubrechen (10, 30 oder 60 Sekunden). Ein Countdown läuft, „Abbrechen,
nicht senden" stoppt ihn. Erst nach Ablauf wird gesendet. Der Wert 0 schaltet
die Bedenkzeit aus.

### Passwort-Prüfung beim Senden (seit v0.9.7)

Jede Transaktion erfordert die Eingabe des Wallet-Passworts. Es muss zum
geöffneten Wallet gehören.

---

## Was ist in der ZIP-Datei?

| Datei | Beschreibung |
|-------|--------------|
| `DOI-Wallet-iX.exe` | Das Hauptprogramm |
| `config/config.example.yaml` | Konfigurations-Vorlage (eigene Keys eintragen) |
| `DOI-Wallet-iX-Schnellstart.md/.pdf` | Kurzanleitung |
| `DOI-Wallet-iX-Benutzerhandbuch.md/.pdf` | Ausführliche Dokumentation |
| `DOI-Wallet-iX-Installationsanleitung.md/.pdf` | Diese Anleitung |

---

## Deinstallation

> ⚠️ **ACHTUNG:** Ihre Wallet-Dateien (`wallet-1.dat` usw.) liegen normalerweise
> im selben Ordner wie das Programm. Wer den Ordner löscht, löscht auch sie.
> Ohne Seed-Phrase ist das Guthaben dann verloren.

1. Wallet über „Beenden“ schließen.
2. Prüfen, ob die Seed-Phrase (24 Wörter) jedes Wallets auf Papier vorliegt.
3. Alle `.dat`-Dateien an einen sicheren Ort kopieren, bei Bedarf auch
   `tx_notes.json` mit Ihren Transaktions-Notizen.
4. Erst danach den Ordner löschen. Er kann in `config/config.yaml` Ihre
   API-Keys enthalten, leeren Sie deshalb auch den Papierkorb.

---

## Hilfe und Kontakt

| Kanal | Adresse |
|-------|---------|
| E-Mail | support@webanizer.de |
| GitHub | [github.com/neubuot/doichain-wallet-xt-public](https://github.com/neubuot/doichain-wallet-xt-public) |
| Doichain | [www.doichain.org](https://www.doichain.org) |

---

© 2026 Ottmar Neuburger, WEBanizer AG – MIT License
