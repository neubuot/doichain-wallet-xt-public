# 🔗 Doichain Wallet XT

[![Doichain Seal](https://doi-api.sendlabs.de/seal/github/neubuot/doichain-wallet-xt-public/seal.svg)](https://doi-api.sendlabs.de/seal/github/neubuot/doichain-wallet-xt-public)

**Multi-Chain Desktop Wallet für Doichain (DOI), Tron (TRX), USDT TRC-20 mit XT.com Exchange-Integration.**

![Version](https://img.shields.io/badge/version-0.9.15-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Python](https://img.shields.io/badge/python-3.11+-yellow)

---

## ✨ Features

- **DOI Wallet** – Doichain mit SegWit-Unterstützung (Bech32, HRP: `dc`)
- **TRX Wallet** – Tron-Blockchain (TRX Transfers)
- **USDT Wallet** – Tether TRC-20 Token auf Tron
- **XT.com Exchange** – Live-Preise, Orderbuch, VWAP, Kontosaldo
- **Sichere Verschlüsselung** – AES-256-GCM mit scrypt KDF
- **BIP-39 Seed** – 24-Wort Seed-Phrase, ein Seed für alle Chains
- **QR-Codes** – Empfangsadressen als QR-Code
- **Desktop GUI** – Aufgeräumte dunkle Oberfläche mit CustomTkinter
- **CLI-Modus** – Interaktive Kommandozeile (`wallet_app.py`)

---

## 🚀 Installation

### Voraussetzungen

- Python 3.11 oder höher
- Windows 10/11 (für EXE) oder Linux/macOS

### Schnellstart

```bash
git clone https://github.com/neubuot/doichain-wallet-xt-public.git
cd doichain-wallet-xt-public
pip install -r requirements.txt
```

### GUI starten

```bash
python wallet_gui.py
```

### CLI starten

```bash
python wallet_app.py
```

---

## 📦 Windows EXE erstellen

```bash
# Build-Script ausführen:
build_exe.bat

# Oder manuell:
python -m pip install --require-hashes --only-binary :all: -r requirements-lock.txt
python -m PyInstaller wallet_gui.spec --clean --noconfirm
```

Die EXE wird erstellt unter: `dist/DOI-Wallet-iX.exe`

---

## ⚙️ Konfiguration

API-Keys werden in `config/config.yaml` gespeichert:

```yaml
tron:
  api_key: "dein-trongrid-api-key"

xt_com:
  api_key: "dein-xt-api-key"
  api_secret: "dein-xt-secret"
```

> ⚠️ `config.yaml` ist in `.gitignore` – niemals API-Keys commiten!

---

## 🏗️ Projektstruktur

```
doichain-wallet-xt-public/
├── wallet_gui.py           # Desktop GUI (CustomTkinter)
├── wallet_app.py           # CLI-Interface
├── wallet_gui.spec         # PyInstaller Build-Config
├── build_exe.bat           # Windows Build-Script
├── requirements.txt        # Python-Abhängigkeiten
├── requirements-lock.txt   # geprüfte Versionen für die EXE
├── config/
│   └── config.yaml         # API-Keys (nicht im Repo)
├── assets/                 # Programmsymbol
└── src/
    ├── ui/
    │   ├── theme.py            # Farben, Schriften, Symbole, Zahlen
    │   └── bausteine.py        # Dialoge, Felder, Transaktionsliste
    ├── wallet/
    │   ├── wallet_manager.py   # Unified Wallet Manager
    │   ├── doi_wallet.py       # Doichain (SegWit)
    │   ├── tron_wallet.py      # Tron (TRX + USDT)
    │   ├── tron_crypto.py      # Tron Signierung
    │   └── crypto_utils.py     # Kryptographie-Utilities
    └── exchange/
        └── xt_client.py        # XT.com REST API Client
```

---

## 🔐 Sicherheit

- **AES-256-GCM** Verschlüsselung der Wallet-Datei
- **scrypt** Key Derivation (N=2²⁰, r=8, p=1)
- **BIP-39** standardkonforme Seed-Phrase (24 Wörter)
- **Kein Klartext** – Private Keys werden niemals unverschlüsselt gespeichert
- **Lokale Speicherung** – Keine Cloud, kein Tracking

---

## 📋 Lizenz

MIT License – Siehe [LICENSE](LICENSE)

---

## 👤 Autor

**Ottmar Neuburger**
WEBanizer AG

GitHub: [neubuot](https://github.com/neubuot)

---

*Doichain Wallet XT ist ein Community-Projekt und kein finanzielles Produkt. Nutzung auf eigenes Risiko.*
