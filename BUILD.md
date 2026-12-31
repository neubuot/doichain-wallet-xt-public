# DOI-Wallet-iX – Build & Distribution
# =====================================
# © 2026 Ottmar Neuburger, WEBanizer AG – MIT License


## Voraussetzungen

- **Python 3.10+** (https://python.org)
- **Visual C++ Build Tools** (für bip-utils Kompilierung)
  → https://visualstudio.microsoft.com/visual-cpp-build-tools/
  → Bei der Installation "Desktop-Entwicklung mit C++" auswählen


## EXE erstellen (Automatisch)

```powershell
.\build_exe.ps1
```

Das Script installiert alle Abhängigkeiten und erstellt `dist\DOI-Wallet-iX.exe`.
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
pip install -r requirements.txt
pip install pyinstaller

# 2. Cache bereinigen
Get-ChildItem -Path . -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

# 3. EXE bauen
pyinstaller wallet_gui.spec --clean --noconfirm

# 4. Ergebnis
.\dist\DOI-Wallet-iX.exe
```


## Distribution (ZIP für IT-Muffel)

**Nie den Ordner `dist` als Ganzes packen.** Wird das Wallet dort gestartet,
legt es in `dist` Wallet-Dateien (`wallet-1.dat` usw.) und in
`dist\config\config.yaml` die eigenen API-Keys ab. Beides käme sonst mit in
die ZIP-Datei.

Der folgende Befehl kopiert nur EXE, Konfigurations-Vorlage und Handbücher in
einen neuen, leeren Ordner und packt diesen. Vorher die Version anpassen:

```powershell
$version = "0.9.12"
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

### "bip-utils" kompiliert nicht
→ Visual C++ Build Tools installieren (s.o.)
→ Alternativ: `pip install bip-utils --only-binary :all:`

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
# icon='assets/doi-wallet.ico',             # Icon einkommentieren
```

In `wallet_gui.py` ändern:
```python
APP_VERSION = "1.0.0"                       # Version hochsetzen
# Beta-Warnung entfernen
```
