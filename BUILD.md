# DOI-Wallet-iX – Build & Distribution
# =====================================
# © 2026 Ottmar Neuburger, WEBanizer AG – MIT License


## Voraussetzungen

- **Python 3.14, 64 Bit** (https://python.org). Dafür gelten die Prüfsummen in
  `requirements-lock.txt`. Aus dem Quelltext läuft das Wallet ab Python 3.11.


## EXE erstellen (Automatisch)

```powershell
.\build_exe.ps1
```

Das Script installiert genau die Versionen aus `requirements-lock.txt` und
erstellt `dist\DOI-Wallet-iX.exe`. Für eine Veröffentlichung vorher den Ordner
`venv` umbenennen, damit in einer frischen Umgebung gebaut wird.
Für die Weitergabe die Datei mit Versionsnummer umbenennen
(z. B. `DOI-Wallet-iX-0-9-8.exe`), damit Anwender alte und neue Builds
unterscheiden können.

**Hinweis Onefile-Build (seit v0.9.8 dokumentiert):** Die EXE entpackt sich
beim Start nach `%TEMP%\_MEIxxxxxx`. Läuft das Wallet tagelang, kann Windows
(Speicheroptimierung, Datenträgerbereinigung) oder ein Virenscanner diesen
Ordner leeren. Alles, was das Programm erst zur Laufzeit von dort nachlädt,
fehlt dann. Seit v0.9.8 sind die kritischen Ressourcen deshalb eingebettet
(BIP-39-Wortliste) bzw. werden beim Start nach `%LOCALAPPDATA%\DOI-Wallet-iX`
kopiert (CA-Zertifikate). Neue Laufzeit-Ressourcen bitte nach demselben
Muster behandeln oder auf einen Onedir-Build (`runtime_tmpdir`/`COLLECT`)
umstellen. Der Info-Dialog zeigt unter „Ressourcen", ob Temp-Ordner und
CA-Bundle noch vorhanden sind.


## EXE erstellen (Manuell)

```powershell
# 1. Abhängigkeiten
python -m pip install --require-hashes --only-binary :all: -r requirements-lock.txt

# 2. Cache bereinigen
Get-ChildItem -Path . -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# 3. EXE bauen
python -m PyInstaller wallet_gui.spec --clean --noconfirm

# 4. Ergebnis
.\dist\DOI-Wallet-iX.exe
```


## Bibliotheken aktualisieren

Vor jeder Veröffentlichung auf bekannte Schwachstellen prüfen und nur anheben, was
nötig ist. Große Versionssprünge (web3, customtkinter) brauchen eigene Tests.

```powershell
pip install pip-tools pip-audit
python -m pip_audit -r requirements-lock.txt --no-deps --disable-pip
# einzelnes Paket anheben, das Ergebnis mit git diff ansehen
python -m piptools compile --generate-hashes --allow-unsafe --strip-extras --no-annotate --no-header --upgrade-package certifi --output-file requirements-lock.txt requirements.txt
```

Der Befehl ersetzt die Kopfzeilen der Datei, und PyInstaller muss danach wieder
enthalten sein. Dafür in `requirements.txt` vorübergehend das `#` vor
`pyinstaller` entfernen.

Bekannt und hingenommen: `ecdsa` (CVE-2024-23342). Der Angriff betrifft eine andere
Kurve und braucht genaue Zeitmessungen an vielen Unterschriften. Eine Korrektur
ist nicht geplant.


## Distribution (ZIP für IT-Muffel)

**Nie den Ordner `dist` als Ganzes packen.** Wird das Wallet dort gestartet,
legt es in `dist` Wallet-Dateien (`wallet-1.dat` usw.) und in
`dist\config\config.yaml` die eigenen API-Keys ab. Beides käme sonst mit in
die ZIP-Datei.

Der folgende Befehl kopiert nur EXE, Konfigurations-Vorlage und Handbücher in
einen neuen, leeren Ordner und packt diesen. Vorher die Version anpassen:

Vorher die drei PDF-Handbücher im Hauptordner aus den Dateien in `docs` neu erzeugen,
sonst liegt dem Paket ein alter Stand bei.

```powershell
$version = "0.9.15"
$paket = Join-Path $env:TEMP "DOI-Wallet-iX-$(New-Guid)"
New-Item -ItemType Directory "$paket\config" | Out-Null
Copy-Item "dist\DOI-Wallet-iX.exe" $paket
Copy-Item "config\config.example.yaml" "$paket\config"
foreach ($name in "Schnellstart", "Benutzerhandbuch", "Installationsanleitung") {
    Copy-Item "DOI-Wallet-iX-$name.pdf", "docs\DOI-Wallet-iX-$name.md" $paket
}
Compress-Archive -Path "$paket\*" -DestinationPath "DOI-Wallet-iX-v$version-win64.zip"

# Vor der Weitergabe prüfen: genau diese acht Dateien, keine .dat, keine config.yaml
Get-ChildItem $paket -Recurse -File | Select-Object Name, Length
```

Der Empfänger muss nur die ZIP entpacken und die EXE starten – kein Python nötig!


## Dateistruktur nach Build

```
dist/
├── DOI-Wallet-iX.exe     ← Hauptprogramm (alles in einer Datei!)
└── config/
    └── config.example.yaml  ← Vorlage für API-Keys, RPC-URLs
```


## Häufige Probleme

### Die Bibliotheken lassen sich nicht installieren
→ Python 3.14 (64 Bit) verwenden, für andere Versionen fehlen die Prüfsummen

### Antivirus blockiert die EXE
→ False Positive – PyInstaller-EXEs werden oft fälschlicherweise markiert
→ Projektordner und dist-Ordner als Ausnahme hinzufügen

### EXE startet nicht / Fenster schließt sofort
→ Die EXE im Terminal starten um Fehlermeldungen zu sehen:
```powershell
cd dist
.\DOI-Wallet-iX.exe
```

### "console=True" vs "console=False"
→ In der Beta: `console=True` im .spec (Debug-Ausgaben sichtbar)
→ Für Release: `console=False` setzen (kein schwarzes Fenster)


## Für Release-Version (später)

In `wallet_gui.spec` ändern:
```python
console=False,                              # Kein Konsolenfenster
```

In `wallet_gui.py` ändern:
```python
APP_VERSION = "1.0.0"                       # Version hochsetzen
# Beta-Warnung entfernen
```
