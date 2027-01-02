#!/usr/bin/env python3
"""
DOI-Wallet-iX – Desktop GUI
==================================

Grafische Benutzeroberfläche für das Multi-Chain Wallet (DOI/TRX/USDT/ETH/wDOI)
mit XT.com Exchange-Integration.

© 2026 Ottmar Neuburger, WEBanizer AG
Open Source – MIT License
https://github.com/neubuot/doichain-wallet-xt-public
"""

import os
import sys
import json
import tkinter as tk
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import customtkinter as ctk

# Zentrales Logging statt print("[DEBUG]...") – Level via config general.log_level
logger = logging.getLogger(__name__)

# QR-Code Support
try:
    import qrcode
    HAS_QR = True
except ImportError:
    HAS_QR = False

# Projektroot
PROJECT_ROOT = Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.ui import theme
from src.ui.bausteine import (
    Dialogfenster, RuhigesFenster, UmsatzListe, arbeitsflaeche, feld, karte, knopf, text, textfeld,
    textfeld_setzen, umschalter,
)
from src.ui.theme import (
    COLOR_ACCENT, COLOR_ACCENT_HOVER, COLOR_ACCENT_TEXT, COLOR_BG, COLOR_CARD, COLOR_ERROR,
    COLOR_FIELD, COLOR_HOVER, COLOR_LINE, COLOR_SIDEBAR, COLOR_SUCCESS, COLOR_TEXT, COLOR_TEXT_DIM,
    COLOR_WARNING, MONO, RADIUS_BUTTON, RADIUS_CARD, WAEHRUNGEN, logo, muenze, schrift, symbol,
    zahl, zahl_genau, zahl_lesen,
)

WalletManager = None  # setzt _lade_kern()
_kern_faden = None


def _lade_kern():
    """
    Laedt Wallet, Netzwerk und Export (zusammen gut eine Sekunde).

    Beim Programmstart laeuft das neben der Oberflaeche her (_kern_im_hintergrund),
    beim Import als Modul sofort.
    """
    global WalletManager, XTClient, OrderUnklar, VersandUnklar, tx_export, _verify_wordlist
    global empfaenger_gesperrt
    global validate_tron_address, validate_doi_address, validate_eth_address
    from src.wallet.tron_crypto import validate_tron_address
    from src.wallet.crypto_utils import validate_address as validate_doi_address
    from src.wallet.eth_wallet import validate_eth_address
    from src.wallet.bip39_wordlist import verify_wordlist as _verify_wordlist
    try:
        from src.exchange.xt_client import OrderUnklar, XTClient
    except ImportError:
        XTClient = None
    from src.utils import tx_export
    from src.wallet.fehler import VersandUnklar
    from src.wallet.wallet_manager import WalletManager, empfaenger_gesperrt


def _kern_im_hintergrund():
    """Startet _lade_kern(), waehrend das Fenster schon zu sehen ist."""
    global _kern_faden
    _kern_faden = threading.Thread(target=_lade_kern, daemon=True)
    _kern_faden.start()


def _kern_bereit():
    """Wartet, bis der Kern geladen ist. Ladefehler werden hier sichtbar."""
    if _kern_faden is not None:
        _kern_faden.join()
    if WalletManager is None:
        _lade_kern()


if __name__ != "__main__":
    _lade_kern()


def ensure_persistent_ca_bundle() -> Optional[str]:
    """
    v0.9.8: CA-Zertifikatsbundel (certifi) aus dem fluechtigen PyInstaller-
    Temp-Verzeichnis in einen dauerhaften Ordner kopieren.

    Hintergrund: Im Onefile-Build liegt cacert.pem unter %TEMP%\\_MEIxxxxxx.
    Wird dieser Ordner waehrend einer laengeren Laufzeit bereinigt, schlagen
    alle HTTPS-Aufrufe (TronGrid, Blockscout, XT.com) fehl. Ziel:
    %LOCALAPPDATA%\\DOI-Wallet-iX\\cacert.pem. requests/urllib3 lesen den
    Pfad aus REQUESTS_CA_BUNDLE bzw. SSL_CERT_FILE.

    Returns: Pfad des verwendeten Bundles oder None (dann Standardverhalten).
    """
    if not getattr(sys, "frozen", False):
        return None
    try:
        import filecmp
        import shutil
        import certifi
        src = certifi.where()
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        target_dir = Path(base) / APP_NAME
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / "cacert.pem"
        # Nach Inhalt vergleichen: gleich grosse Buendel koennen sich unterscheiden
        if not (target.exists() and filecmp.cmp(src, target, shallow=False)):
            neu = target.with_suffix(f".{os.getpid()}.tmp")
            shutil.copyfile(src, neu)
            os.replace(neu, target)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", str(target))
        os.environ.setdefault("SSL_CERT_FILE", str(target))
        return str(target)
    except Exception as e:  # nicht kritisch
        logger.warning("CA-Bundle konnte nicht persistiert werden: %s", e)
        return None


def _ca_bundle_path() -> Optional[str]:
    """Bevorzugt das persistierte Bundle (siehe ensure_persistent_ca_bundle)."""
    env = os.environ.get("REQUESTS_CA_BUNDLE")
    if env and os.path.exists(env):
        return env
    try:
        import certifi
        return certifi.where()
    except ImportError:
        return None


# ──────────────────────────────────────────────
# Konfiguration
# ──────────────────────────────────────────────

APP_NAME = "DOI-Wallet-iX"
APP_VERSION = "0.9.15"
COPYRIGHT = "© 2026 Ottmar Neuburger, WEBanizer AG"
LICENSE_INFO = "Open Source – MIT License"
GITHUB_URL = "https://github.com/neubuot/doichain-wallet-xt-public"
WALLET_FILE = "wallet.dat"
MAX_WALLET_SLOTS = 10

OK = "✓"  # vor Erfolgsmeldungen


def _config_path() -> Path:
    """
    Pfad der config.yaml: im EXE-Betrieb im Ordner config neben der EXE (wie im
    Handbuch beschrieben). PROJECT_ROOT ist dort das Temp-Verzeichnis _MEI...,
    das beim Beenden geloescht wird, gespeicherte Einstellungen gingen verloren.
    """
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else PROJECT_ROOT
    return base / "config" / "config.yaml"


def free_wallet_path(preferred: str, reserved=()) -> str:
    """
    Dateiname fuer ein neues Wallet, der keine vorhandene Datei ueberschreibt.
    Belegt ist ein Name auch, wenn nur seine State-Datei existiert oder ein
    anderer Tab ihn benutzt.
    """
    taken = {os.path.abspath(p) for p in reserved if p}

    def _free(path):
        return not (os.path.exists(path) or os.path.exists(path + ".state.json")
                    or os.path.abspath(path) in taken)

    if _free(preferred):
        return preferred
    n = 1
    while not _free(f"wallet-{n}.dat"):
        n += 1
    return f"wallet-{n}.dat"


# Text, wenn eine vorhandene config.yaml nicht lesbar ist. Sie wird dann nie überschrieben.
_konfig_fehler = ""


def load_config():
    """Lädt config.yaml. Eine unlesbare Datei gilt als leer und wird gemeldet."""
    global _konfig_fehler
    from src.utils.config import KonfigFehler, lese_datei
    try:
        config = lese_datei(_config_path())
        _konfig_fehler = ""
        return config
    except KonfigFehler as e:
        logger.warning("Einstellungen nicht lesbar: %s", e)
        _konfig_fehler = str(e)
    return {}


def save_config(config: dict):
    """Speichert config.yaml."""
    from src.utils.config import schreibe_datei
    try:
        schreibe_datei(_config_path(), config)
        return True
    except Exception as e:
        logger.warning("Einstellungen nicht gespeichert: %s", e)
        return False


def setup_logging():
    """Konfiguriert das Logging-Level aus config general.log_level (Default: WARNING)."""
    level_name = str(
        load_config().get("general", {}).get("log_level", "WARNING")
    ).upper()
    level = getattr(logging, level_name, logging.WARNING)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


# ──────────────────────────────────────────────
# Eigener Passwort-Dialog (maskiert)
# ──────────────────────────────────────────────

class PasswordConfirmDialog(Dialogfenster):
    """
    Passwort-Bestätigungs-Dialog mit maskierter Eingabe.

    detail: hervorgehobene Zeile zum Vergleichen (z.B. Empfaengeradresse).
    """

    def __init__(self, parent, title: str, message: str, detail: str = ""):
        super().__init__(parent, title, 500)
        self._result = None
        self.kopf(title)
        text(self, message, 13, justify="left", wraplength=444).pack(fill="x", padx=28, pady=(2, 8))

        if detail:
            kasten = ctk.CTkFrame(self, fg_color=COLOR_FIELD, corner_radius=RADIUS_BUTTON)
            kasten.pack(fill="x", padx=28, pady=(2, 12))
            ctk.CTkLabel(kasten, text=detail, font=(MONO, 16), text_color=COLOR_WARNING,
                         wraplength=410).pack(padx=14, pady=12)

        text(self, "Wallet-Passwort", 12, farbe=COLOR_TEXT_DIM).pack(fill="x", padx=28)
        self._entry = feld(self, show="●")
        self._entry.pack(fill="x", padx=28, pady=(2, 0))
        self._entry.bind("<Return>", lambda e: self._confirm())
        self.knopfzeile(("Abbrechen", self._cancel, "neben"), ("Bestätigen", self._confirm, "haupt"))
        self.fertig(self._entry)

    def _confirm(self):
        self._result = self._entry.get()
        self.destroy()

    def _cancel(self):
        self._result = None
        self.destroy()

    abbrechen = _cancel

    def get_input(self):
        self.wait_window()
        return self._result


# ──────────────────────────────────────────────
# Hilfsfunktionen
# ──────────────────────────────────────────────

def shorten_addr(addr, n=8):
    if len(addr) <= n * 2 + 3:
        return addr
    return f"{addr[:n]}...{addr[-n:]}"

def group_addr(addr):
    """Vollstaendige Adresse in Viererbloecken, zum Vergleichen vor dem Senden."""
    return " ".join(addr[i:i + 4] for i in range(0, len(addr), 4))


# ──────────────────────────────────────────────
# Startup Dialog
# ──────────────────────────────────────────────

class Hintergrunddialog(Dialogfenster):
    """
    Dialog, der seine Arbeit in einem eigenen Thread erledigt.

    Das Entschluesseln dauert absichtlich rund eine Sekunde (scrypt). So bleibt
    das Fenster dabei bedienbar, und ein Fehler steht im selben Dialog.
    """

    _beschaeftigt = False

    def ausfuehren(self, arbeit, knopf_, wartetext, fehlerfeld, danach):
        """arbeit() im Thread, danach(ergebnis) im Fenster, Fehler ins fehlerfeld."""
        if self._beschaeftigt:
            return
        self._beschaeftigt = True
        vorher = knopf_.cget("text")
        knopf_.configure(state="disabled", text=wartetext)
        fehlerfeld.configure(text="")
        ergebnis = {}

        def _lauf():
            try:
                ergebnis["wert"] = arbeit()
            except Exception as e:
                logger.debug("Wallet nicht geoeffnet: %s", type(e).__name__)
                ergebnis["fehler"] = str(e) or type(e).__name__

        faden = threading.Thread(target=_lauf, daemon=True)
        faden.start()

        def _warten():
            if faden.is_alive():
                self.after(30, _warten)
                return
            self._beschaeftigt = False
            if "fehler" in ergebnis:
                knopf_.configure(state="normal", text=vorher)
                fehlerfeld.configure(text=ergebnis["fehler"])
            else:
                danach(ergebnis["wert"])

        self.after(30, _warten)


class StartupDialog(Hintergrunddialog):
    """
    Dialog zum Erstellen, Wiederherstellen und Öffnen eines Wallets.

    herstellen(action, data) legt das Wallet an und laeuft im Hintergrund.
    datei: bekannte Wallet-Datei. direkt: gleich nach ihrem Passwort fragen.
    """

    def __init__(self, parent, herstellen, datei=None, direkt=False):
        super().__init__(parent, f"{APP_NAME} – Start", 480)
        self.result = None  # Rueckgabe von herstellen()
        self._herstellen = herstellen
        self._pending_action = self._pending_path = None
        self._datei = datei

        self._wahl = ctk.CTkFrame(self, fg_color="transparent")
        self._baue_wahl(self._wahl)
        self._eingabe = ctk.CTkFrame(self, fg_color="transparent")
        self._baue_eingabe(self._eingabe)

        self._wahl.pack(fill="both", expand=True)
        self.fertig()
        if direkt:
            self._load_existing()

    def _baue_wahl(self, f):
        ctk.CTkLabel(f, text="", image=logo(64)).pack(pady=(30, 10))
        ctk.CTkLabel(f, text=APP_NAME, font=schrift(24, True), text_color=COLOR_TEXT).pack()
        ctk.CTkLabel(f, text="Ein Wallet für DOI, TRX, USDT, ETH und wDOI",
                     font=schrift(13), text_color=COLOR_TEXT_DIM).pack(pady=(2, 20))
        if self._datei:
            knopf(f, f"{Path(self._datei).name} öffnen", self._load_existing, "haupt", "offen",
                  46).pack(fill="x", padx=36, pady=(0, 10))
        art = "neben" if self._datei else "haupt"
        for beschriftung, befehl, bild in (
                ("Neues Wallet erstellen", self._create_new, "neu"),
                ("Mit Seed-Wörtern wiederherstellen", self._restore_seed, "wieder"),
                ("Andere Wallet-Datei öffnen", self._load_file, "ordner")):
            knopf(f, beschriftung, befehl, art, bild, 46).pack(fill="x", padx=36, pady=(0, 10))
            art = "neben"
        ctk.CTkLabel(f, text=f"{COPYRIGHT}\n{LICENSE_INFO}", font=schrift(11),
                     text_color=COLOR_TEXT_DIM).pack(pady=(10, 18))

    def _baue_eingabe(self, f):
        knopf(f, "Zurück", self._zurueck, "still", "zurueck", 32, width=96,
              anchor="w").pack(anchor="w", padx=20, pady=(16, 4))
        self._pw_label = text(f, "", 20, True)
        self._pw_label.pack(fill="x", padx=36)
        self._pw_hinweis = text(f, "", 13, farbe=COLOR_TEXT_DIM, justify="left", wraplength=408)
        self._pw_hinweis.pack(fill="x", padx=36, pady=(2, 12))

        self._seed_frame = ctk.CTkFrame(f, fg_color="transparent")
        text(self._seed_frame, "Seed-Wörter, durch Leerzeichen getrennt", 12,
             farbe=COLOR_TEXT_DIM).pack(fill="x")
        self._seed_entry = ctk.CTkTextbox(
            self._seed_frame, height=96, font=(MONO, 14), fg_color=COLOR_FIELD, wrap="word",
            text_color=COLOR_TEXT,
            border_width=1, border_color=COLOR_LINE, corner_radius=RADIUS_BUTTON)
        self._seed_entry.pack(fill="x", pady=(2, 10))
        self._seed_entry.bind("<Tab>", lambda e: (self._pw_entry.focus_set(), "break")[1])

        self._pw_frame = ctk.CTkFrame(f, fg_color="transparent")
        self._pw_frame.pack(fill="x", padx=36)
        self._pw_name = text(self._pw_frame, "Passwort", 12, farbe=COLOR_TEXT_DIM)
        self._pw_name.pack(fill="x")
        self._pw_entry = feld(self._pw_frame, show="●")
        self._pw_entry.pack(fill="x", pady=(2, 10))
        self._pw_entry.bind("<Return>", lambda e: self._pw_confirm())

        self._pw2_frame = ctk.CTkFrame(self._pw_frame, fg_color="transparent")
        text(self._pw2_frame, "Passwort wiederholen", 12, farbe=COLOR_TEXT_DIM).pack(fill="x")
        self._pw2_entry = feld(self._pw2_frame, show="●")
        self._pw2_entry.pack(fill="x", pady=(2, 10))
        self._pw2_entry.bind("<Return>", lambda e: self._pw_confirm())

        self._pw_error = text(f, "", 13, farbe=COLOR_ERROR, justify="left", wraplength=408)
        self._pw_error.pack(fill="x", padx=36)
        self._pw_confirm_btn = knopf(f, "", self._pw_confirm, "haupt", hoehe=44)
        self._pw_confirm_btn.pack(fill="x", padx=36, pady=(8, 26))

    _TEXTE = {
        # Aktion: (Ueberschrift, Hinweis, Knopf)
        "create": ("Neues Wallet", "Vergib ein Passwort mit mindestens 8 Zeichen. Es schützt die "
                   "Wallet-Datei auf diesem PC. Danach siehst du deine 24 Seed-Wörter.",
                   "Wallet erstellen"),
        "restore": ("Wallet wiederherstellen", "Gib deine 12, 18 oder 24 Seed-Wörter ein und "
                    "vergib ein neues Passwort für diesen PC.", "Wiederherstellen"),
        "load": ("Wallet öffnen", "", "Öffnen"),
    }

    def _show_password(self, action, path=None):
        """Zeigt die Eingabe für die gewählte Aktion."""
        self._pending_action, self._pending_path = action, path
        titel, hinweis, beschriftung = self._TEXTE[action]
        self._pw_label.configure(text=titel)
        self._pw_hinweis.configure(text=hinweis or f"Datei: {path}")
        self._pw_confirm_btn.configure(text=beschriftung)
        self._pw_error.configure(text="")
        self._pw_entry.delete(0, "end")
        self._pw2_entry.delete(0, "end")
        if action == "restore":
            self._seed_frame.pack(fill="x", padx=36, before=self._pw_frame)
        else:
            self._seed_frame.pack_forget()
        if action == "load":
            self._pw2_frame.pack_forget()
        else:
            self._pw2_frame.pack(fill="x")
        self._wahl.pack_forget()
        self._eingabe.pack(fill="both", expand=True)
        self.fertig(self._seed_entry if action == "restore" else self._pw_entry)

    def _zurueck(self):
        if not self._beschaeftigt:
            self._eingabe.pack_forget()
            self._wahl.pack(fill="both", expand=True)
            self.fertig()

    def _pw_confirm(self):
        """Eingaben prüfen und das Wallet im Hintergrund öffnen oder anlegen."""
        password, action = self._pw_entry.get(), self._pending_action
        data = {"password": password, "path": self._pending_path}
        fehler = None
        if action == "load":
            if not password:
                fehler = "Bitte das Passwort eingeben."
        elif len(password) < 8:
            fehler = "Das Passwort braucht mindestens 8 Zeichen."
        elif password != self._pw2_entry.get():
            fehler = "Die beiden Passwörter sind verschieden."
        if action == "restore":
            woerter = self._seed_entry.get("1.0", "end").lower().split()
            data["mnemonic"] = " ".join(woerter)
            if len(woerter) not in (12, 18, 24):
                fehler = f"Es müssen 12, 18 oder 24 Wörter sein, eingegeben sind {len(woerter)}."
        if fehler:
            self._pw_error.configure(text=fehler)
            return

        def _danach(ergebnis):
            self.result = ergebnis
            self.destroy()

        self.ausfuehren(lambda: self._herstellen(action, data), self._pw_confirm_btn,
                        "Einen Moment …", self._pw_error, _danach)

    def _create_new(self):
        self._show_password("create")

    def _restore_seed(self):
        self._show_password("restore")

    def _load_existing(self):
        self._show_password("load", self._datei)

    def _load_file(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(
            parent=self, title="Wallet-Datei auswählen",
            filetypes=[("Wallet", "*.dat *.wallet"), ("Alle", "*.*")],
        )
        if path:
            self._show_password("load", path)

    def abbrechen(self):
        if not self._beschaeftigt:
            self.result = None
            self.destroy()


class EntsperrDialog(Hintergrunddialog):
    """
    Passwort eines beim letzten Mal geöffneten Wallets abfragen.

    ergebnis: "offen", "weiter" (uebersprungen) oder "anderes" (Startdialog).
    """

    def __init__(self, parent, name, datei, oeffnen, mehrere=False):
        super().__init__(parent, f"{APP_NAME} – {name}", 440)
        self.ergebnis, self.fuer_alle, self.passwort = "weiter", False, None
        self._oeffnen = oeffnen
        ctk.CTkLabel(self, text="", image=logo(52)).pack(pady=(26, 8))
        ctk.CTkLabel(self, text=f"{name} öffnen", font=schrift(20, True),
                     text_color=COLOR_TEXT).pack()
        ctk.CTkLabel(self, text=str(datei), font=schrift(12), text_color=COLOR_TEXT_DIM,
                     wraplength=380).pack(pady=(0, 14))
        self._entry = feld(self, "Passwort", show="●", hoehe=42)
        self._entry.pack(fill="x", padx=32)
        self._entry.bind("<Return>", lambda e: self._bestaetigen())
        self._alle = ctk.BooleanVar(value=False)
        if mehrere:
            ctk.CTkCheckBox(
                self, text="Dasselbe Passwort für die weiteren Wallets verwenden",
                variable=self._alle, font=schrift(12), text_color=COLOR_TEXT, checkbox_width=20,
                checkbox_height=20, fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                border_color=COLOR_TEXT_DIM, border_width=2).pack(anchor="w", padx=32, pady=(12, 0))
        self._fehler = text(self, "", 13, farbe=COLOR_ERROR, justify="left", wraplength=376)
        self._fehler.pack(fill="x", padx=32, pady=(4, 0))
        self._knopf = knopf(self, "Öffnen", self._bestaetigen, "haupt", hoehe=44)
        self._knopf.pack(fill="x", padx=32, pady=(4, 8))
        unten = ctk.CTkFrame(self, fg_color="transparent")
        unten.pack(fill="x", padx=32, pady=(0, 18))
        knopf(unten, "Anderes Wallet", lambda: self._ende("anderes"), "still",
              width=130).pack(side="left")
        knopf(unten, "Überspringen", lambda: self._ende("weiter"), "still",
              width=130).pack(side="right")
        self.fertig(self._entry)

    def _bestaetigen(self):
        pw = self._entry.get()
        if not pw:
            self._fehler.configure(text="Bitte das Passwort eingeben.")
            return

        def _danach(_):
            self.passwort, self.fuer_alle = pw, bool(self._alle.get())
            self._ende("offen")

        self.ausfuehren(lambda: self._oeffnen(pw), self._knopf, "Wird geöffnet …",
                        self._fehler, _danach)

    def _ende(self, ergebnis):
        if not self._beschaeftigt:
            self.ergebnis = ergebnis
            self.destroy()

    def abbrechen(self):
        self._ende("weiter")


# ──────────────────────────────────────────────
# Seed-Anzeige Dialog
# ──────────────────────────────────────────────

class SeedDialog(Dialogfenster):
    """Zeigt die Seed-Phrase nach dem Erstellen an."""

    def __init__(self, parent, mnemonic: str):
        super().__init__(parent, "Seed-Wörter sichern", 580)
        words = mnemonic.split()
        self.kopf("Deine Seed-Wörter",
                  f"Schreibe diese {len(words)} Wörter in dieser Reihenfolge auf Papier. Nur damit "
                  "kannst du dein Wallet wiederherstellen, wenn der PC oder das Passwort weg ist.")
        raster = ctk.CTkFrame(self, fg_color=COLOR_CARD, corner_radius=RADIUS_CARD)
        raster.pack(padx=28, fill="x")
        for i, word in enumerate(words):
            row, col = divmod(i, 4)
            text(raster, f"{i+1:2d}  {word}", farbe=COLOR_TEXT).grid(
                row=row, column=col, padx=12, pady=4, sticky="w")
        for kind in raster.winfo_children():
            kind.configure(font=(MONO, 14))
        raster.grid_columnconfigure((0, 1, 2, 3), weight=1)
        text(self, "Nicht fotografieren, nicht speichern und niemandem zeigen. Wer die Wörter "
                   "kennt, hat Zugriff auf dein Geld.", 13, farbe=COLOR_WARNING, justify="left",
             wraplength=520).pack(fill="x", padx=28, pady=(12, 0))
        self.knopfzeile(("Ich habe die Wörter aufgeschrieben", self.destroy, "haupt"))
        self.fertig()


# ──────────────────────────────────────────────
# Hauptfenster
# ──────────────────────────────────────────────

class WalletApp(RuhigesFenster, ctk.CTk):
    """Hauptfenster der Wallet-Anwendung."""

    def __init__(self):
        super().__init__()
        tk.Wm.withdraw(self)  # mainloop() zeigt es, sobald alles aufgebaut ist
        self.title(APP_NAME)
        # Auf kleinen Bildschirmen niedriger, damit unten nichts verschwindet
        _, oben, _, unten = arbeitsflaeche(self)
        hoehe = int(min(720, (unten - oben) / self._get_window_scaling() - Dialogfenster.TITEL))
        self.geometry(f"1000x{max(hoehe, 600)}")
        self.minsize(860, 600)
        self.configure(fg_color=COLOR_BG)
        theme.zuruecksetzen()
        self.after(10, lambda: theme.fenstersymbol(self))
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.wm: Optional[WalletManager] = None
        self.xt: Optional[XTClient] = None
        self._balances = {"doi": 0, "trx": 0, "usdt": 0, "eth": 0, "wdoi": 0}
        # v0.9.8: Status je Waehrung ("ok" | "stale" | "error" | "unknown"),
        # damit ein fehlgeschlagener Abruf nicht als "0" erscheint.
        self._bal_status = {}
        self._doi_connected = False
        self._price_doi = 0.0
        self._preis_alt = 0  # Zeitpunkt des Kurses, wenn er veraltet ist, sonst 0

        # Multi-Wallet Slots
        self._wallet_slots = []
        for i in range(MAX_WALLET_SLOTS):
            self._wallet_slots.append({
                "name": f"Wallet-{i+1}",
                "wm": None,
                "xt": None,
                "balances": {"doi": 0, "trx": 0, "usdt": 0, "eth": 0, "wdoi": 0},
                "bal_status": {},
                "doi_connected": False,
                "price_doi": 0.0, "preis_alt": 0,
                "dat_file": None,
                "loaded": False, "was_loaded": False, "hist_data": {},
            })
        self._active_slot = 0
        self._tab_scroll_offset = 0
        self._block_heights = {"doi": 0, "eth": 0}  # Aktuelle Block-Hoehen

        # v0.9.6: Auto-Refresh-Timer fuer die TX-Liste (60s, nur waehrend
        # der "history"-Tab sichtbar ist)
        self._current_page: str = "dashboard"
        self._history_autorefresh_id = None
        self.HISTORY_AUTOREFRESH_MS = 60_000  # 60 Sekunden

        # Generationszaehler gegen ueberlappende History-Refreshes:
        # nur das Ergebnis der juengsten Generation wird uebernommen.
        self._hist_gen = 0
        self._hist_loading = False

        # In-Memory-Cache fuer geladene Roh-Transaktionen (txid → verbose dict).
        # Bestaetigte TXs sind unveraenderlich, daher chain-global cachebar –
        # spart beim 60s-Auto-Refresh dutzende ElectrumX-Roundtrips.
        self._tx_cache = {}

        # Sauberes Beenden: Worker duerfen nach Fenster-Schliessen kein
        # self.after() mehr aufrufen; laufende Sends werden abgefragt.
        self._closing = False
        self._send_in_progress = self._send_vorbereitung = False
        self._order_unklar = {}        # Orders ohne Antwort: {Angaben: Kennung}
        self._order_laeuft = False
        self._verbucht = set()         # Transaktions-IDs, die im Tageslimit stehen
        self._konfig_gemeldet = False
        self._xt_ruht = False          # XT.com führt das Handelspaar nicht
        self._export_running = False   # v0.9.8: Export laeuft (Worker-Thread)

        # Verzoegerter Einzelklick auf Wallet-Tabs (Doppelklick = Umbenennen)
        self._tab_click_after_id = None

        # Anzeige
        self._gezeigt = None          # Seite, die gerade zu sehen ist
        self._tab_ansicht = None      # zuletzt gezeichneter Stand der Wallet-Leiste
        self._meldung_label = self._meldung_id = None
        self._hist_data = {}          # {chain: [tx, ...]}
        self._hist_status_text = ""
        self._recv_adressen, self._recv_doi_index = {}, 0
        self._qr_speicher = {}

        # Killer Features
        self._tx_notes = {}       # {tx_hash: "notiz"}
        self._daily_limit_eur = 0  # 0 = kein Limit
        self._undo_seconds = 0     # 0 = sofort senden
        self._daily_sends = {}     # {datum: betrag_eur}
        self._load_tx_notes()
        self._load_safety_settings()

        # Layout
        self._build_sidebar()
        self._build_content_area()
        self._build_wallet_tabs()

        # Seiten: die erste sofort, die uebrigen, sobald das Fenster steht
        self._pages, self._felder = {}, {}
        self._show_page("dashboard")
        self.after(600, self._seiten_vorbereiten)

        # Startup
        self.after(50, self._startup)

    # ──────────────────────────────────────
    # Layout
    # ──────────────────────────────────────

    def _build_sidebar(self):
        """Seitenleiste mit Navigation und Verbindungsstatus."""
        self.sidebar = ctk.CTkFrame(self, width=212, fg_color=COLOR_SIDEBAR, corner_radius=0)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        kopf = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        kopf.pack(fill="x", padx=16, pady=(18, 18))
        ctk.CTkLabel(kopf, text="", image=logo(38)).pack(side="left", padx=(0, 10))
        text(kopf, APP_NAME, 15, True, height=20).pack(anchor="w")
        text(kopf, f"Version {APP_VERSION} Beta", 11, farbe=COLOR_TEXT_DIM, height=16).pack(anchor="w")

        # Navigation: (Seite, Beschriftung, Symbol)
        self._nav_buttons = {}
        self._nav_bilder = {}
        for page_id, label, bild in (
                ("dashboard", "Übersicht", "start"), ("send", "Senden", "senden"),
                ("receive", "Empfangen", "empfangen"), ("history", "Transaktionen", "liste"),
                ("exchange", "Börse", "boerse"), ("settings", "Einstellungen", "einstellungen")):
            self._nav_bilder[page_id] = (symbol(bild, 18, COLOR_TEXT_DIM), symbol(bild, 18, COLOR_ACCENT_TEXT))
            btn = ctk.CTkButton(
                self.sidebar, text="  " + label, font=schrift(14), height=42, anchor="w",
                image=self._nav_bilder[page_id][0], fg_color="transparent",
                hover_color=COLOR_HOVER, text_color=COLOR_TEXT_DIM, corner_radius=RADIUS_BUTTON,
                command=lambda p=page_id: self._show_page(p))
            btn.pack(fill="x", padx=10, pady=1)
            self._nav_buttons[page_id] = btn

        for label, bild, befehl in (("Beenden", "aus", self._on_close),
                                    ("Info", "info", self._show_info_dialog)):
            knopf(self.sidebar, "  " + label, befehl, "still", bild, 34, anchor="w").pack(
                side="bottom", fill="x", padx=10, pady=(0, 10 if befehl == self._on_close else 0))

        # Verbindungen: ein Punkt je Netzwerk, darunter eine kurze Meldung
        netz = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        netz.pack(side="bottom", fill="x", padx=20, pady=(0, 8))
        self.conn_label = text(netz, "Verbinde …", 11, farbe=COLOR_TEXT_DIM, height=18)
        self.conn_label.pack(fill="x")
        reihe = ctk.CTkFrame(netz, fg_color="transparent")
        reihe.pack(fill="x")
        self._netzpunkte = {}
        for name in ("DOI", "Tron", "ETH"):
            punkt = text(reihe, "●", 15, farbe=COLOR_LINE, height=18, width=12)
            punkt.pack(side="left")
            text(reihe, name, 11, farbe=COLOR_TEXT_DIM, height=18).pack(side="left", padx=(3, 10))
            self._netzpunkte[name] = punkt
        text(self.sidebar, "Beta: nur kleine Beträge", 11, farbe=COLOR_WARNING,
             height=18).pack(side="bottom", fill="x", padx=20, pady=(0, 4))

    def _build_content_area(self):
        """Hauptinhalt mit Platz fuer die Wallet-Leiste."""
        self._right_panel = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self._right_panel.pack(side="left", fill="both", expand=True)
        self.content = ctk.CTkFrame(self._right_panel, fg_color="transparent", corner_radius=0)
        self.content.pack(side="top", fill="both", expand=True)

    def _meldung(self, inhalt, farbe=COLOR_SUCCESS):
        """Kurze Einblendung unten im Fenster, verschwindet von selbst."""
        if self._meldung_id is not None:
            self.after_cancel(self._meldung_id)
        if self._meldung_label is None:
            self._meldung_label = ctk.CTkLabel(
                self, font=schrift(13, True), fg_color=COLOR_HOVER, corner_radius=RADIUS_BUTTON,
                height=38, padx=18)
        self._meldung_label.configure(text=inhalt, text_color=farbe)
        self._meldung_label.place(in_=self._right_panel, relx=.5, rely=.97, anchor="s")
        self._meldung_label.lift()

        def _weg():
            self._meldung_id = None
            self._meldung_label.place_forget()
        self._meldung_id = self.after(2200, _weg)

    def _zeige_verbindung(self):
        """Punkte in der Seitenleiste: gruen verbunden, rot getrennt."""
        stand = {"DOI": self._doi_connected, "Tron": bool(self.wm and self.wm.tron),
                 # _connected statt is_connected: das fragt den Server und haelt das Fenster an
                 "ETH": bool(self.wm and self.wm.eth and getattr(self.wm.eth, "_connected", False))}
        for name, verbunden in stand.items():
            self._netzpunkte[name].configure(text_color=COLOR_SUCCESS if verbunden else COLOR_ERROR)
        fehlt = [n for n, v in stand.items() if not v]
        self.conn_label.configure(
            text="Verbunden" if not fehlt else "Getrennt: " + ", ".join(fehlt),
            text_color=COLOR_TEXT_DIM if not fehlt else COLOR_WARNING)

    def _build_wallet_tabs(self):
        """Leiste mit den Wallets und dem Knopf zum Hinzufügen."""
        self._tab_bar = ctk.CTkFrame(self._right_panel, height=48, fg_color=COLOR_SIDEBAR,
                                     corner_radius=0)
        self._tab_bar.pack(side="top", fill="x", before=self.content)
        self._tab_bar.pack_propagate(False)

        self._tab_left_btn = knopf(self._tab_bar, "", lambda: self._scroll_tabs(-1), "still",
                                   "links", 30, width=30)
        self._tab_right_btn = knopf(self._tab_bar, "", lambda: self._scroll_tabs(1), "still",
                                    "rechts", 30, width=30)
        self._tab_neu_btn = knopf(self._tab_bar, "Wallet hinzufügen", self._add_wallet, "still",
                                  "neu", 32, width=150)
        self._tab_container = ctk.CTkFrame(self._tab_bar, fg_color="transparent", height=36)
        self._tab_container.pack(side="left", padx=(18, 0))

        self._tab_buttons = []
        for i in range(MAX_WALLET_SLOTS):
            btn = ctk.CTkButton(
                self._tab_container, text=self._wallet_slots[i]["name"], width=110, height=32,
                font=schrift(13), fg_color="transparent", hover_color=COLOR_HOVER,
                text_color=COLOR_TEXT_DIM, corner_radius=RADIUS_BUTTON,
                command=lambda idx=i: self._on_tab_click(idx))
            btn.bind("<Double-Button-1>", lambda e, idx=i: self._rename_tab(idx))
            btn.bind("<Button-3>", lambda e, idx=i: self._tab_menu(e, idx))
            self._tab_buttons.append(btn)
        self._tab_bar.bind("<Configure>", lambda e: self._render_visible_tabs())
        self._update_tab_buttons()

    def _benutzte_slots(self):
        """Plätze, die in der Leiste erscheinen: geöffnet oder mit bekannter Datei."""
        return [i for i, s in enumerate(self._wallet_slots)
                if s["loaded"] or (s["dat_file"] and os.path.exists(s["dat_file"]))]

    def _render_visible_tabs(self):
        """Zeigt die Wallets, die in die Leiste passen. Pfeile nur bei Bedarf."""
        slots = self._benutzte_slots()
        breite = self._tab_bar.winfo_width() / self._tab_bar._get_widget_scaling()
        if breite < 100:
            breite = 780  # Fenster ist noch nicht gezeichnet
        frei = breite - 36 - (160 if len(slots) < MAX_WALLET_SLOTS else 0)
        platz = max(1, int(frei // 122))
        if len(slots) > platz:
            platz = max(1, int((frei - 72) // 122))
        self._tab_scroll_offset = max(0, min(self._tab_scroll_offset, len(slots) - platz))
        start = self._tab_scroll_offset
        ansicht = (tuple(slots[start:start + platz]), len(slots) > platz, len(slots))
        if ansicht == self._tab_ansicht:
            return
        self._tab_ansicht = ansicht

        for w in (*self._tab_buttons, self._tab_left_btn, self._tab_right_btn, self._tab_neu_btn):
            w.pack_forget()
        if len(slots) > platz:
            self._tab_left_btn.pack(side="left", padx=(10, 0), before=self._tab_container)
            self._tab_right_btn.pack(side="left", after=self._tab_container)
        for i in slots[start:start + platz]:
            self._tab_buttons[i].pack(side="left", padx=(0, 6))
        if len(slots) < MAX_WALLET_SLOTS:
            self._tab_neu_btn.pack(side="right", padx=(0, 18))

    def _scroll_tabs(self, direction):
        """Blättert die Wallet-Leiste um einen Eintrag."""
        self._tab_scroll_offset += direction
        self._render_visible_tabs()

    def _tab_menu(self, ereignis, index):
        """Rechtsklick auf ein Wallet."""
        menue = tk.Menu(self, tearoff=0, bg=COLOR_CARD, fg=COLOR_TEXT, bd=0,
                             activebackground=COLOR_ACCENT, activeforeground="white")
        menue.add_command(label="Umbenennen", command=lambda: self._rename_tab(index))
        menue.tk_popup(ereignis.x_root, ereignis.y_root)

    def _add_wallet(self):
        """Weiteres Wallet im ersten freien Platz anlegen oder öffnen."""
        belegt = self._benutzte_slots()
        frei = [i for i in range(MAX_WALLET_SLOTS) if i not in belegt]
        if frei:
            self._open_wallet_for_slot(frei[0])

    def _safe_after(self, ms, callback):
        """
        after()-Wrapper fuer Hintergrund-Threads: waehrend des Beendens
        (self._closing) werden Callbacks verworfen, damit kein Worker mehr
        auf zerstoerte Tk-Widgets zugreift.
        """
        if self._closing:
            return None
        try:
            return self.after(ms, callback)
        except Exception:
            return None

    def _cancel_pending_tab_click(self):
        """Storniert einen anstehenden (verzoegerten) Einzelklick auf einen Tab."""
        if self._tab_click_after_id is not None:
            try:
                self.after_cancel(self._tab_click_after_id)
            except Exception:
                pass
            self._tab_click_after_id = None

    def _on_tab_click(self, index):
        """
        Klick auf ein Wallet. Geöffnete Wallets wechseln sofort.

        Nur bei einem noch gesperrten wird ~250 ms gewartet, damit ein
        Doppelklick (Umbenennen) nicht den Dialog zum Oeffnen startet.
        """
        self._cancel_pending_tab_click()
        if self._wallet_slots[index]["loaded"]:
            self._do_tab_click(index)
        else:
            self._tab_click_after_id = self.after(
                250, lambda idx=index: self._do_tab_click(idx))

    def _do_tab_click(self, index):
        """Fuehrt den (ggf. verzoegerten) Tab-Wechsel aus."""
        self._tab_click_after_id = None
        slot = self._wallet_slots[index]
        if not slot["loaded"]:
            self._open_wallet_for_slot(index)
            return
        if index == self._active_slot:
            return

        # Aktuellen Slot-State speichern
        self._save_slot_state(self._active_slot)

        # Neuen Slot aktivieren
        self._active_slot = index
        self._restore_slot_state(index)

        # UI aktualisieren
        self._update_tab_buttons()
        self._update_addresses()
        self._update_receive_page()
        self._refresh_dashboard()
        # v0.9.6: bei Slot-Wechsel auch History neu laden, sonst sieht der User
        # einen alten Snapshot des neuen Slots (z.B. ohne die soeben getaetigte Tx).
        if getattr(self, "_current_page", None) == "history":
            self._refresh_history_async(force=True)

    def _save_slot_state(self, index):
        """
        Speichert den aktuellen State in einen Slot.

        Salden, Status, Verbindung und Kurs stehen dort schon: Alle Abrufe schreiben
        zuerst in den Slot. Ein Zurueckschreiben ersetzte neuere Werte durch die
        angezeigten und trennte laufende Abrufe von ihrem Ziel.
        """
        slot = self._wallet_slots[index]
        slot["wm"] = self.wm
        slot["xt"] = self.xt
        if "_incomplete" in self._hist_data:
            # Nur fertig geladene Listen: Der Export verwendet sie weiter
            slot["hist_data"] = self._hist_data.copy()

    def _restore_slot_state(self, index):
        """Stellt den State eines Slots wieder her."""
        slot = self._wallet_slots[index]
        self.wm = slot["wm"]
        self.xt = slot["xt"]
        self._balances = slot["balances"].copy()
        self._bal_status = dict(slot.get("bal_status", {}))
        self._doi_connected = slot["doi_connected"]
        self._kurs_uebernehmen(slot)
        self._hist_data = slot.get("hist_data", {}).copy()

        self._zeige_verbindung()

    def _update_tab_buttons(self):
        """Aktualisiert Namen, Farben und Schloss-Symbole der Wallets."""
        for i, btn in enumerate(self._tab_buttons):
            slot = self._wallet_slots[i]
            aktiv, offen = i == self._active_slot and slot["loaded"], slot["loaded"]
            btn.configure(
                text=slot["name"], image=None if offen else symbol("schloss", 12, COLOR_TEXT_DIM),
                fg_color=COLOR_HOVER if aktiv else "transparent",
                text_color=COLOR_ACCENT_TEXT if aktiv else COLOR_TEXT if offen else COLOR_TEXT_DIM)
        self._render_visible_tabs()

    def _wallet_herstellen(self, action, data):
        """
        Wallet anlegen, wiederherstellen oder öffnen (laeuft im Hintergrund).

        Returns: {"wm", "dat_file", "mnemonic"}, mnemonic nur bei neuen Wallets.
        """
        _kern_bereit()
        wm = WalletManager(tron_api_key=load_config().get("tron", {}).get("api_key", ""))
        mnemonic = None
        if action == "load":
            wm.load(data["path"], data["password"])
            return {"wm": wm, "dat_file": data["path"], "mnemonic": None}
        if action == "create":
            mnemonic = wm.create(data["password"])
        else:
            wm.restore(data["mnemonic"], data["password"])
        dat_file = self._new_wallet_path(data["slot"])
        wm.save(dat_file)
        return {"wm": wm, "dat_file": dat_file, "mnemonic": mnemonic}

    def _slot_belegen(self, index, wm, dat_file):
        """Traegt ein geoeffnetes Wallet in einen Slot ein."""
        slot = self._wallet_slots[index]
        slot.update(wm=wm, dat_file=dat_file, loaded=True, hist_data={}, bal_status={},
                    balances={"doi": 0, "trx": 0, "usdt": 0, "eth": 0, "wdoi": 0},
                    doi_connected=False, price_doi=0.0, preis_alt=0)
        if XTClient:
            xt_conf = load_config().get("xt_com", {})
            slot["xt"] = XTClient(api_key=xt_conf.get("api_key", ""),
                                  api_secret=xt_conf.get("api_secret", ""))

    def _slot_aktivieren(self, index):
        """Zeigt das Wallet eines Slots an."""
        self._active_slot = index
        self._restore_slot_state(index)
        self._update_tab_buttons()
        self._save_tab_config()
        self._update_addresses()
        self._update_receive_page()
        self._refresh_dashboard()
        if not self._konfig_gemeldet:
            self._konfig_gemeldet = True
            self.after(400, self._konfig_pruefen)

    def _konfig_pruefen(self):
        """Unlesbare Einstellungen melden, ein noch lesbares XT-Secret verschlüsseln."""
        from src.utils.config import geheimnis_lesbar
        config = load_config()
        if _konfig_fehler:
            self._show_error(f"{_konfig_fehler}\n\nTageslimit, Bedenkzeit und API-Schlüssel sind "
                             "deshalb nicht aktiv. Die Datei bleibt unverändert, bis sie berichtigt ist.")
        elif geheimnis_lesbar(_config_path()):
            save_config(config)

    def _new_wallet_path(self, index):
        """Freier Dateiname fuer ein neues Wallet in diesem Slot."""
        return free_wallet_path(f"wallet-{index+1}.dat",
                                [s.get("dat_file") for s in self._wallet_slots])

    def _open_wallet_for_slot(self, index, auswahl=False):
        """
        Startdialog fuer einen Slot. True, wenn danach ein Wallet offen ist.

        auswahl: erst fragen, was geoeffnet werden soll, statt gleich nach dem
        Passwort der bekannten Datei.
        """
        belegt = self._benutzte_slots()
        datei = self._wallet_slots[index]["dat_file"] if index in belegt else None
        if not belegt and os.path.exists(WALLET_FILE):
            datei = WALLET_FILE
        dialog = StartupDialog(
            self, lambda action, data: self._wallet_herstellen(action, {**data, "slot": index}),
            datei, direkt=bool(datei) and not auswahl)
        self.wait_window(dialog)
        if dialog.result is None:
            return False

        # Aktuellen State speichern bevor wir wechseln
        if self._wallet_slots[self._active_slot]["loaded"]:
            self._save_slot_state(self._active_slot)
        ergebnis = dialog.result

        # Bereits bekannte Datei in ihrem Platz oeffnen, statt sie doppelt zu fuehren
        pfad = os.path.abspath(ergebnis["dat_file"])
        for i in self._benutzte_slots():
            if os.path.abspath(self._wallet_slots[i]["dat_file"] or "") == pfad:
                if self._wallet_slots[i]["loaded"]:
                    self._do_tab_click(i)  # ist schon offen
                    return True
                index = i
        # Neues Wallet nicht in einen Platz legen, der eine andere Datei kennt
        fremd = self._wallet_slots[index]["dat_file"]
        if fremd and os.path.exists(fremd) and os.path.abspath(fremd) != pfad:
            frei = [i for i in range(MAX_WALLET_SLOTS) if i not in self._benutzte_slots()]
            index = frei[0] if frei else index

        self._slot_belegen(index, ergebnis["wm"], ergebnis["dat_file"])
        if ergebnis["mnemonic"]:
            self.wait_window(SeedDialog(self, ergebnis["mnemonic"]))
        self._slot_aktivieren(index)

        # Verbindungen im Hintergrund
        threading.Thread(target=self._connect_and_refresh, daemon=True).start()
        return True

    def _rename_tab(self, index):
        """Doppelklick oder Rechtsklick auf ein Wallet: Name ändern."""
        # Anstehenden Einzelklick stornieren – Doppelklick hat Vorrang
        self._cancel_pending_tab_click()
        dialog = Dialogfenster(self, "Wallet umbenennen", 380)
        dialog.kopf("Wallet umbenennen")
        name_entry = feld(dialog)
        name_entry.pack(fill="x", padx=28, pady=(4, 0))
        name_entry.insert(0, self._wallet_slots[index]["name"])
        name_entry.select_range(0, "end")

        def confirm(event=None):
            new_name = name_entry.get().strip()
            if new_name:
                self._wallet_slots[index]["name"] = new_name
                self._update_tab_buttons()
                self._save_tab_config()
            dialog.destroy()

        name_entry.bind("<Return>", confirm)
        dialog.knopfzeile(("Abbrechen", dialog.destroy, "neben"), ("Speichern", confirm, "haupt"))
        dialog.fertig(name_entry)

    def _zeige_tx(self, tx):
        """Einzelheiten einer Transaktion mit Notiz."""
        tx_hash = tx.get("hash", "")
        dialog = Dialogfenster(self, "Transaktion", 560)
        dialog.kopf(tx.get("betrag", ""), f"{tx.get('titel', '')} · {tx.get('status', '')}",
                    COLOR_SUCCESS if tx.get("direction") == "received" else COLOR_TEXT)
        daten = ctk.CTkFrame(dialog, fg_color=COLOR_CARD, corner_radius=RADIUS_CARD)
        daten.pack(fill="x", padx=28)

        def _adresse(wert):
            """Tron liefert Adressen teils hexadezimal, gezeigt wird die uebliche Form."""
            if isinstance(wert, str) and len(wert) == 42 and wert.startswith("41"):
                return self._tron_hex_to_base58(wert) or wert
            return wert

        block = tx.get("block", tx.get("height", 0))
        for name, wert in (("Von", _adresse(tx.get("from"))), ("An", _adresse(tx.get("to"))),
                           ("Block", str(block) if block and block > 0 else ""),
                           ("Transaktions-ID", tx_hash)):
            if not wert:
                continue
            text(daten, name, 12, farbe=COLOR_TEXT_DIM, height=18).pack(fill="x", padx=16, pady=(8, 0))
            ctk.CTkLabel(daten, text=wert, font=(MONO, 13), text_color=COLOR_TEXT, anchor="w",
                         justify="left", wraplength=460, height=20).pack(fill="x", padx=16)
        ctk.CTkFrame(daten, height=10, fg_color="transparent").pack()
        if not tx_hash:
            dialog.knopfzeile(("Schließen", dialog.destroy, "haupt"))
            dialog.fertig()
            return

        knopf(dialog, "Transaktions-ID kopieren", lambda: self._copy_to_clipboard(tx_hash),
              "neben", "kopieren").pack(fill="x", padx=28, pady=(10, 4))
        text(dialog, "Notiz, nur auf diesem PC sichtbar", 12, farbe=COLOR_TEXT_DIM).pack(
            fill="x", padx=28, pady=(6, 0))
        note_entry = feld(dialog, "Zum Beispiel: Bezahlung für Website")
        note_entry.pack(fill="x", padx=28, pady=(2, 0))
        if tx_hash in self._tx_notes:
            note_entry.insert(0, self._tx_notes[tx_hash])

        def save(event=None):
            note = note_entry.get().strip()
            if note != self._tx_notes.get(tx_hash, ""):
                if note:
                    self._tx_notes[tx_hash] = note
                else:
                    del self._tx_notes[tx_hash]
                self._save_tx_notes()
                self._render_history(keep_scroll=True)
            dialog.destroy()

        note_entry.bind("<Return>", save)
        dialog.knopfzeile(("Schließen", dialog.destroy, "neben"), ("Notiz speichern", save, "haupt"))
        dialog.fertig(note_entry)

    def _seite(self, page_id):
        """Seite holen, beim ersten Mal aufbauen."""
        if page_id not in self._pages:
            page = tk.Frame(self.content, bg=COLOR_BG)
            self._pages[page_id] = page
            # Erst die endgueltige Breite, dann der Inhalt: Sonst tasten sich umbrechende
            # Texte Schritt fuer Schritt heran und ordnen die Seite jedes Mal neu an.
            self._felder[page_id] = []
            self._seite_verdecken(page_id)
            getattr(self, f"_create_{page_id}_page")(page)
            # Felder, die mit der Tabulatortaste erreichbar sind
            offen, felder = [page], []
            while offen:
                w = offen.pop()
                offen.extend(w.winfo_children())
                if w.winfo_class() in ("Entry", "Text", "Canvas"):
                    felder.append((w, str(tk.Misc.cget(w, "takefocus"))))
            self._felder[page_id] = felder
            self._seite_verdecken(page_id)
        return self._pages[page_id]

    def _seite_verdecken(self, page_id):
        """
        Schiebt eine Seite neben das Fenster und nimmt ihre Felder aus der Tab-Folge.

        Aushaengen (pack_forget) kostet beim Zurueckholen 5 bis 60 ms, weil Tk
        jedes Element neu einhaengt. Verschieben kostet rund 1 ms.
        """
        seite = self._pages[page_id]
        vorbild = self._pages.get(self._gezeigt, seite)
        seite.place(x=-20000, y=0, relwidth=0, relheight=0,
                    width=max(vorbild.winfo_width(), 200), height=max(vorbild.winfo_height(), 200))
        for w, _ in self._felder[page_id]:
            tk.Misc.configure(w, takefocus=0)

    def _seiten_vorbereiten(self):
        """Baut die übrigen Seiten nacheinander auf, während das Programm wartet."""
        for page_id in self._nav_buttons:
            if page_id not in self._pages:
                self._seite(page_id)
                self.after(40, self._seiten_vorbereiten)
                return

    def _save_tab_config(self):
        """Speichert Tab-Namen und Zuordnungen in tab_config.json."""
        cfg = []
        for i, slot in enumerate(self._wallet_slots):
            cfg.append({
                "name": slot["name"],
                "dat_file": slot["dat_file"],
                "was_loaded": slot["loaded"],
            })
        try:
            with open("tab_config.json", "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def _load_tab_config(self):
        """Laedt Tab-Namen und Zuordnungen aus tab_config.json."""
        try:
            if os.path.exists("tab_config.json"):
                with open("tab_config.json", "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                for i, entry in enumerate(cfg):
                    if i < MAX_WALLET_SLOTS:
                        self._wallet_slots[i]["name"] = entry.get("name", f"Wallet-{i+1}")
                        self._wallet_slots[i]["dat_file"] = entry.get("dat_file")
                        self._wallet_slots[i]["was_loaded"] = entry.get("was_loaded", False)
                        self._tab_buttons[i].configure(text=self._wallet_slots[i]["name"])
        except Exception:
            pass

    def _load_tx_notes(self):
        """Laedt Transaktions-Notizen aus tx_notes.json."""
        try:
            if os.path.exists("tx_notes.json"):
                with open("tx_notes.json", "r", encoding="utf-8") as f:
                    self._tx_notes = json.load(f)
        except Exception:
            self._tx_notes = {}

    def _save_tx_notes(self):
        """Speichert Transaktions-Notizen in tx_notes.json."""
        try:
            with open("tx_notes.json", "w", encoding="utf-8") as f:
                json.dump(self._tx_notes, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def _load_safety_settings(self):
        """Laedt Tageslimit und Undo-Timer aus config."""
        config = load_config()
        safety = config.get("safety", {})
        self._daily_limit_eur = safety.get("daily_limit_eur", 0)
        self._undo_seconds = safety.get("undo_seconds", 0)
        # Tagesumsaetze laden
        try:
            if os.path.exists("daily_sends.json"):
                with open("daily_sends.json", "r", encoding="utf-8") as f:
                    self._daily_sends = json.load(f)
        except Exception:
            self._daily_sends = {}

    def _save_safety_settings(self):
        """Speichert Tageslimit und Undo-Timer in config."""
        config = load_config()
        config["safety"] = {
            "daily_limit_eur": self._daily_limit_eur,
            "undo_seconds": self._undo_seconds,
        }
        return save_config(config)

    def _save_daily_sends(self):
        """Speichert Tagesumsaetze."""
        try:
            with open("daily_sends.json", "w", encoding="utf-8") as f:
                json.dump(self._daily_sends, f, indent=2)
        except Exception:
            pass

    def _get_today_sent_eur(self):
        """Gibt den heutigen Gesamtbetrag in EUR zurueck."""
        from datetime import date
        today = date.today().isoformat()
        return self._daily_sends.get(today, 0.0)

    def _add_daily_send(self, amount_eur):
        """Fuegt einen Betrag zum heutigen Tagesumsatz hinzu."""
        from datetime import date
        today = date.today().isoformat()
        self._daily_sends[today] = self._daily_sends.get(today, 0.0) + amount_eur
        self._save_daily_sends()

    def _show_page(self, page_id):
        """Zeigt eine Seite an."""
        seite = self._seite(page_id)
        if page_id != self._gezeigt:
            if self._gezeigt:
                self._seite_verdecken(self._gezeigt)
                self._nav_buttons[self._gezeigt].configure(
                    fg_color="transparent", text_color=COLOR_TEXT_DIM,
                    image=self._nav_bilder[self._gezeigt][0])
                self.focus_set()  # Tastatureingaben nicht in die verdeckte Seite
            self._nav_buttons[page_id].configure(
                fg_color=COLOR_HOVER, text_color=COLOR_TEXT, image=self._nav_bilder[page_id][1])
            s = self._get_window_scaling()
            seite.place(x=int(28 * s), y=int(18 * s), relwidth=1, relheight=1,
                        width=-int(52 * s), height=-int(34 * s))
            for w, vorher in self._felder[page_id]:
                tk.Misc.configure(w, takefocus=vorher)
            self._gezeigt = page_id

        # v0.9.6: aktuellen Page-Namen merken (fuer Auto-Refresh-Timer)
        self._current_page = page_id

        # Refresh bei Seitenwechsel
        if page_id == "dashboard":
            # Cache-Hygiene: alte Mempool-Eintraege koennen inzwischen bestaetigt
            # oder evictet sein – Dashboard frisch validieren bevor Salden angezeigt
            self._validate_unconfirmed_async()
            self._refresh_dashboard()
        elif page_id == "send":
            self._on_chain_select(self._send_chain.get())
        elif page_id == "exchange":
            self._refresh_exchange()
        elif page_id == "receive":
            self._update_receive_page()
        elif page_id == "history":
            # v0.9.6: jeder Tab-Aufruf triggert frischen Fetch (war: nur bei leerem Cache)
            self._refresh_history_async()

        # v0.9.6: Auto-Refresh nur waehrend "history" sichtbar
        self._tick_history_autorefresh()

    def _seitenkopf(self, page, titel):
        """Ueberschrift, rechts ist Platz fuer Knoepfe."""
        kopf = ctk.CTkFrame(page, fg_color="transparent")
        kopf.pack(fill="x", pady=(0, 12))
        text(kopf, titel, 22, True).pack(side="left")
        return kopf

    def _tick_history_autorefresh(self):
        """
        Startet/stoppt den 60-Sekunden-Auto-Refresh der TX-Liste in Abhaengigkeit
        davon, ob der "history"-Tab gerade aktiv ist. Wird bei jedem Page-Wechsel
        aufgerufen und nach jeder eigenen Iteration via self.after() erneut.
        """
        # Alten geplanten Aufruf aufraeumen
        if self._history_autorefresh_id is not None:
            try:
                self.after_cancel(self._history_autorefresh_id)
            except Exception:
                pass
            self._history_autorefresh_id = None

        # Nur weiterticken, wenn wir auf dem history-Tab sind
        if self._current_page != "history":
            return

        def _tick():
            self._history_autorefresh_id = None
            if self._current_page != "history":
                return  # User hat inzwischen gewechselt
            try:
                self._refresh_history_async()
            except Exception:
                pass
            # Neu schedulen
            self._tick_history_autorefresh()

        self._history_autorefresh_id = self.after(self.HISTORY_AUTOREFRESH_MS, _tick)

    def _validate_unconfirmed_async(self):
        """
        Stoesst eine Validierung der gecachten unconfirmed-Salden im Hintergrund an.

        Stille Operation – kein UI-Feedback, ausser die Dashboard-Werte aktualisieren
        sich kurz nach Tab-Wechsel auf 'dashboard' selbsttaetig.
        """
        if not self.wm or not self.wm.doi:
            return

        def _do():
            try:
                result = self.wm.doi.validate_unconfirmed()
                if result.get("invalidated", 0) > 0:
                    # Dashboard nach Cache-Update neu rendern
                    self._safe_after(0, self._refresh_dashboard)
            except Exception:
                pass

        threading.Thread(target=_do, daemon=True).start()

    # ──────────────────────────────────────
    # Seiten erstellen
    # ──────────────────────────────────────

    # ── Dashboard ──

    # ── Übersicht ──

    def _create_dashboard_page(self, page):
        kopf = self._seitenkopf(page, "Übersicht")
        self._refresh_btn = knopf(kopf, "Aktualisieren", self._refresh_balances_async, "neben",
                                  "laden", 34, width=130)
        self._refresh_btn.pack(side="right")

        # Gesamtwert und die beiden häufigsten Aktionen
        oben = karte(page)
        oben.pack(fill="x")
        aktionen = ctk.CTkFrame(oben, fg_color="transparent")
        aktionen.pack(side="right", padx=18, pady=18)
        knopf(aktionen, "Senden", lambda: self._show_page("send"), "haupt", "senden", 44,
              width=132).pack(side="left", padx=(0, 10))
        knopf(aktionen, "Empfangen", lambda: self._show_page("receive"), "neben", "empfangen", 44,
              width=132).pack(side="left")
        text(oben, "Geschätzter Gesamtwert", 13, farbe=COLOR_TEXT_DIM, height=20).pack(
            fill="x", padx=18, pady=(14, 0))
        self._total_label = text(oben, "–", 28, True, height=38)
        self._total_label.pack(fill="x", padx=18)
        self._price_label = text(oben, "", 12, farbe=COLOR_TEXT_DIM, height=20)
        self._price_label.pack(fill="x", padx=18, pady=(0, 12))

        # v0.9.8: Hinweis, wenn Salden nicht (vollstaendig) abgerufen werden konnten
        self._bal_warn_label = text(page, "", 12, farbe=COLOR_WARNING, umbruch=True)

        # Guthaben
        self._guthaben = karte(page)
        self._guthaben.pack(fill="x", pady=(12, 0))
        self._guthaben.grid_columnconfigure(1, weight=1)
        self._bal_labels, self._wert_labels = {}, {}
        for i, (kuerzel, (name, netz, *_)) in enumerate(WAEHRUNGEN.items()):
            rand = (10 if i == 0 else 4, 10 if i == 4 else 4)
            ctk.CTkLabel(self._guthaben, text="", image=muenze(kuerzel, 32)).grid(
                row=i, column=0, padx=(18, 12), pady=rand)
            links = ctk.CTkFrame(self._guthaben, fg_color="transparent")
            links.grid(row=i, column=1, sticky="w", pady=rand)
            text(links, kuerzel, 14, True, height=20).pack(fill="x")
            text(links, name if name == netz else f"{name} · {netz}", 11, farbe=COLOR_TEXT_DIM,
                 height=16).pack(fill="x")
            rechts = ctk.CTkFrame(self._guthaben, fg_color="transparent")
            rechts.grid(row=i, column=2, sticky="e", padx=(0, 18), pady=rand)
            self._bal_labels[kuerzel.lower()] = text(rechts, "–", 15, True, height=20, anchor="e")
            self._bal_labels[kuerzel.lower()].pack(fill="x")
            self._wert_labels[kuerzel.lower()] = text(rechts, "", 11, farbe=COLOR_TEXT_DIM,
                                                      height=16, anchor="e")
            self._wert_labels[kuerzel.lower()].pack(fill="x")

        # Adressen, ein Klick kopiert
        adressen = karte(page)
        adressen.pack(fill="x", pady=(12, 0))
        adressen.grid_columnconfigure(1, weight=1)
        self._addr_labels = {}
        for i, (chain, name) in enumerate((("doi", "DOI"), ("tron", "TRX und USDT"),
                                           ("eth", "ETH und wDOI"))):
            rand = (10 if i == 0 else 1, 10 if i == 2 else 1)
            text(adressen, name, 12, farbe=COLOR_TEXT_DIM, height=26).grid(
                row=i, column=0, sticky="w", padx=(18, 16), pady=rand)
            self._addr_labels[chain] = ctk.CTkLabel(adressen, text="–", font=(MONO, 13),
                                                    text_color=COLOR_TEXT, anchor="w", height=26)
            self._addr_labels[chain].grid(row=i, column=1, sticky="w", pady=rand)
            knopf(adressen, "", lambda c=chain: self._kopiere_adresse(c), "still", "kopieren", 26,
                  width=34).grid(row=i, column=2, padx=(0, 14), pady=rand)

        self._update_addresses()

    def _kopiere_adresse(self, chain):
        adresse = self.wm and self.wm.primary_addresses.get(chain)
        if adresse:
            self._copy_to_clipboard(adresse)

    # ── Senden ──

    # ── Senden ──

    _SENDEHINWEIS = {
        "DOI": "Netzwerkgebühr rund 0,0002 DOI, zusätzlich zum Betrag.",
        "TRX": "Die Netzwerkgebühr wird in TRX bezahlt. Lass dafür etwas TRX übrig.",
        "USDT": "USDT gehen über Tron (TRC-20). Dafür müssen mindestens 30 TRX im Wallet liegen.",
        "ETH": "Die Netzwerkgebühr (Gas) kommt zum Betrag dazu und schwankt.",
        "wDOI": "wDOI gehen über Ethereum. Die Netzwerkgebühr (Gas) wird in ETH bezahlt.",
    }

    def _create_send_page(self, page):
        self._seitenkopf(page, "Senden")
        self._send_chain = umschalter(page, list(WAEHRUNGEN), self._on_chain_select, 40, COLOR_CARD)
        self._send_chain.pack(fill="x", pady=(0, 12))

        form = karte(page)
        form.pack(fill="x")

        text(form, "Empfängeradresse", 13, True).pack(fill="x", padx=18, pady=(14, 2))
        zeile = ctk.CTkFrame(form, fg_color="transparent")
        zeile.pack(fill="x", padx=18)
        self._send_addr = feld(zeile, "Adresse einfügen", hoehe=42, font=(MONO, 14))
        self._send_addr.pack(side="left", fill="x", expand=True)
        knopf(zeile, "Einfügen", self._adresse_einfuegen, "neben", "einfuegen", 42,
              width=112).pack(side="left", padx=(8, 0))
        self._send_addr_info = text(form, "", 12, farbe=COLOR_TEXT_DIM, height=20, umbruch=True)
        self._send_addr_info.pack(fill="x", padx=18, pady=(2, 0))

        text(form, "Betrag", 13, True).pack(fill="x", padx=18, pady=(6, 2))
        zeile = ctk.CTkFrame(form, fg_color="transparent")
        zeile.pack(fill="x", padx=18)
        self._send_amount = feld(zeile, "0,00", 220, 42, font=schrift(16))
        self._send_amount.pack(side="left")
        self._send_chain_label = text(zeile, "DOI", 15, True, COLOR_ACCENT_TEXT)
        self._send_chain_label.pack(side="left", padx=12)
        self._send_balance_label = text(zeile, "", 13, farbe=COLOR_TEXT_DIM)
        self._send_balance_label.pack(side="right")
        self._send_amount_info = text(form, "", 12, farbe=COLOR_TEXT_DIM, height=20)
        self._send_amount_info.pack(fill="x", padx=18, pady=(2, 0))
        self._send_fee_label = text(form, "", 12, farbe=COLOR_TEXT_DIM, height=20)
        self._send_fee_label.pack(fill="x", padx=18, pady=(0, 14))
        for eintrag in (self._send_addr, self._send_amount):
            eintrag.bind("<KeyRelease>", lambda e: self._pruefe_eingabe())
            eintrag.bind("<Return>", lambda e: self._do_send())
            # Einfuegen per Maus meldet keinen Tastendruck
            eintrag.bind("<<Paste>>", lambda e: self.after(20, self._pruefe_eingabe), add="+")

        self._send_btn = knopf(page, "Prüfen und senden", self._do_send, "haupt", "senden", 48,
                               font=schrift(15, True))
        self._send_btn.pack(fill="x", pady=(14, 8))
        self._send_status = text(page, "", 13, umbruch=True)
        self._send_status.pack(fill="x")
        self._send_kopieren = knopf(page, "Transaktions-ID kopieren", None, "neben", "kopieren",
                                    width=210)
        self._on_chain_select("DOI")

    def _adresse_einfuegen(self):
        """Zwischenablage in das Adressfeld übernehmen."""
        try:
            inhalt = self.clipboard_get().strip()
        except Exception:
            return
        self._send_addr.delete(0, "end")
        self._send_addr.insert(0, inhalt[:200])
        self._pruefe_eingabe()

    @staticmethod
    def _adresse_gueltig(chain, addr):
        if chain == "DOI":
            return validate_doi_address(addr, bech32_hrp="dc")
        if chain in ("ETH", "wDOI"):
            return validate_eth_address(addr)
        return validate_tron_address(addr)

    def _pruefe_eingabe(self):
        """Prüft Adresse und Betrag schon beim Tippen."""
        chain = self._send_chain.get()
        addr = self._send_addr.get().strip()
        if not addr:
            self._send_addr_info.configure(text="")
        elif self._adresse_gueltig(chain, addr) and empfaenger_gesperrt(chain, addr):
            self._send_addr_info.configure(text=empfaenger_gesperrt(chain, addr), text_color=COLOR_WARNING)
        elif self._adresse_gueltig(chain, addr):
            self._send_addr_info.configure(text=f"{OK} Gültige Adresse für {chain}",
                                           text_color=COLOR_SUCCESS)
        else:
            self._send_addr_info.configure(text=f"Noch keine gültige Adresse für {chain}",
                                           text_color=COLOR_WARNING)

        eingabe = self._send_amount.get().strip()
        if not eingabe:
            self._send_amount_info.configure(text="")
            return
        try:
            amount = zahl_lesen(eingabe)
        except ValueError:
            self._send_amount_info.configure(
                text="Bitte nur eine Zahl eingeben, ohne Tausenderzeichen. Beispiel: 1250,5",
                text_color=COLOR_WARNING)
            return
        if amount > self._balances.get(chain.lower(), 0):
            self._send_amount_info.configure(text="Mehr als verfügbar", text_color=COLOR_WARNING)
            return
        wert = self._wert_usdt(chain, amount)
        self._send_amount_info.configure(
            text=f"Du sendest {zahl_genau(amount)} {chain}"
                 + (f", etwa {zahl(wert, 2)} USDT" if wert else ""), text_color=COLOR_TEXT_DIM)

    def _on_chain_select(self, chain):
        self._send_chain_label.configure(text=chain)
        self._send_balance_label.configure(
            text=f"Verfügbar: {zahl(self._balances.get(chain.lower(), 0))} {chain}")
        self._send_fee_label.configure(text=self._SENDEHINWEIS[chain])
        self._pruefe_eingabe()

    # ── Empfangen ──

    # ── Empfangen ──

    _EMPFANG = {
        # Auswahl: (Schluessel, Waehrungen, Netzwerk, Warnung)
        "DOI": ("doi", "DOI", "Doichain",
                "Nur DOI an diese Adresse senden. Sobald darauf etwas eingegangen ist, erscheint hier "
                "eine neue, das schützt deine Privatsphäre. Alle früheren bleiben gültig."),
        "TRX und USDT": ("tron", "TRX und USDT", "Tron (TRC-20)",
                         "USDT nur über das Netzwerk Tron (TRC-20) schicken lassen. Über ein "
                         "anderes Netzwerk gesendete USDT kommen hier nicht an."),
        "ETH und wDOI": ("eth", "ETH und wDOI", "Ethereum (ERC-20)",
                         "Nur ETH und wDOI über das Netzwerk Ethereum senden."),
    }

    def _create_receive_page(self, page):
        self._seitenkopf(page, "Empfangen")
        self._recv_wahl = umschalter(page, list(self._EMPFANG), lambda _: self._zeige_empfang(), 40,
                                     COLOR_CARD)
        self._recv_wahl.pack(fill="x", pady=(0, 12))

        k = karte(page)
        k.pack(fill="x")
        self._recv_titel = ctk.CTkLabel(k, text="", font=schrift(14, True), text_color=COLOR_TEXT)
        self._recv_titel.pack(pady=(16, 10))
        self._recv_qr = ctk.CTkLabel(k, text="", height=220)
        self._recv_qr.pack()
        self._recv_addr = ctk.CTkLabel(k, text="–", font=(MONO, 16), text_color=COLOR_TEXT,
                                       wraplength=640)
        self._recv_addr.pack(padx=18, pady=(12, 10))
        self._recv_knoepfe = ctk.CTkFrame(k, fg_color="transparent")
        self._recv_knoepfe.pack(pady=(0, 6))
        knopf(self._recv_knoepfe, "Adresse kopieren", self._kopiere_empfang, "haupt", "kopieren", 42,
              width=190).pack(side="left", padx=5)
        self._recv_neu = knopf(self._recv_knoepfe, "Neue Adresse",
                               lambda: self._update_receive_page(generate_new=True), "neben", "laden",
                               42, width=150)
        self._recv_index = ctk.CTkLabel(k, text="", font=schrift(11), text_color=COLOR_TEXT_DIM,
                                        height=16)
        self._recv_index.pack(pady=(0, 12))
        self._recv_hinweis = text(page, "", 13, farbe=COLOR_WARNING, umbruch=True)
        self._recv_hinweis.pack(fill="x", pady=(12, 0))

    def _update_receive_page(self, generate_new=False):
        """Adressen des aktiven Wallets übernehmen, bei Bedarf eine neue DOI-Adresse."""
        if not self.wm:
            return
        adressen = self.wm.primary_addresses
        self._recv_adressen = {c: adressen.get(c, "–") for c in ("doi", "tron", "eth")}
        self._recv_doi_index = 0  # Standard-Adresse ist Index 0
        # Nur vergeben, wenn die Seite zu sehen ist: Jede vergebene Adresse wird beobachtet
        if self.wm.doi and self._current_page == "receive":
            try:
                doi = self.wm.doi
                vorher = doi.get_state()
                if generate_new:
                    doi.get_new_receive_address()
                self._recv_adressen["doi"], self._recv_doi_index = doi.empfangsadresse()
                # Index persistieren, damit Restart nichts verliert
                if doi.get_state() != vorher:
                    self.wm.save_state()
            except Exception as e:
                logger.warning("Neue DOI-Adresse nicht gespeichert: %s", e)
        if "receive" in self._pages:
            self._zeige_empfang()

    def _zeige_empfang(self):
        """Zeigt die gewählte Empfangsadresse mit QR-Code."""
        chain, waehrungen, netz, hinweis = self._EMPFANG[self._recv_wahl.get()]
        adresse = self._recv_adressen.get(chain, "–")
        self._recv_titel.configure(text=f"{waehrungen} · Netzwerk {netz}")
        self._recv_addr.configure(text=group_addr(adresse))
        self._recv_hinweis.configure(text=hinweis)
        if chain == "doi":
            self._recv_neu.pack(side="left", padx=5)
            self._recv_index.configure(text=f"Adresse Nr. {self._recv_doi_index}")
        else:
            self._recv_neu.pack_forget()
            self._recv_index.configure(text="")
        bild = self._qr_bild(adresse) if HAS_QR and adresse != "–" else None
        if bild:
            self._recv_qr.configure(image=bild, text="")

    def _kopiere_empfang(self):
        adresse = self._recv_adressen.get(self._EMPFANG[self._recv_wahl.get()][0])
        if adresse and adresse != "–":
            self._copy_to_clipboard(adresse)

    def _qr_bild(self, adresse):
        """QR-Code als Bild, schon gezeigte Adressen aus dem Speicher."""
        if adresse not in self._qr_speicher:
            if len(self._qr_speicher) > 40:
                self._qr_speicher.clear()
            try:
                qr = qrcode.make(adresse, box_size=8, border=3).get_image().convert("RGB")
            except Exception as e:
                logger.warning("QR-Code nicht erzeugt: %s", e)
                return None
            self._qr_speicher[adresse] = ctk.CTkImage(qr, size=(220, 220))
        return self._qr_speicher[adresse]

    def _copy_to_clipboard(self, inhalt):
        self.clipboard_clear()
        self.clipboard_append(inhalt)
        self._meldung("In die Zwischenablage kopiert")

    # ── Transaktionen ──

    # ── Transaktionen ──

    def _create_history_page(self, page):
        kopf = self._seitenkopf(page, "Transaktionen")
        knopf(kopf, "", self._refresh_history_async, "neben", "laden", 34, width=40).pack(side="right")
        # v0.9.8: Export (CSV / Excel) je Wallet und Waehrung
        knopf(kopf, "Exportieren", self._open_export_dialog, "neben", "speichern", 34,
              width=120).pack(side="right", padx=(0, 8))

        self._hist_filter = umschalter(page, ["Alle", *WAEHRUNGEN], self._on_hist_filter, 36,
                                       COLOR_CARD)
        self._hist_filter.pack(fill="x", pady=(0, 6))

        # Statuszeile: Laden und Fehler, ohne die Liste zu loeschen
        self._hist_status = text(page, self._hist_status_text, 12, farbe=COLOR_WARNING,
                                 umbruch=True, height=20)
        self._hist_status.pack(fill="x", pady=(0, 4))
        self._hist_liste = UmsatzListe(page, self._zeige_tx)
        self._hist_liste.pack(fill="both", expand=True)

    def _on_hist_filter(self, value):
        """Filter gewechselt → Anzeige aktualisieren."""
        self._render_history()

    def _refresh_history_async(self, force=False):
        """
        History im Hintergrund laden.

        Schutz gegen ueberlappende Refreshes (z.B. 60s-Auto-Refresh waehrend
        ein manueller Refresh noch laeuft): Generationszaehler – nur das
        Ergebnis der juengsten Generation wird uebernommen. Laeuft bereits
        ein Load, wird (ausser bei force=True) kein neuer gestartet.
        """
        if self._hist_loading and not force:
            return
        self._hist_gen += 1
        gen = self._hist_gen
        self._hist_loading = True
        slot_idx = self._active_slot

        # Eigene ETH- und wDOI-Sendungen sofort zeigen, auch bevor ein Block sie enthaelt
        eth = getattr(self._wallet_slots[slot_idx]["wm"], "eth", None)
        for waehrung in ("wDOI", "ETH") if eth else ():
            alt = self._hist_data.get(waehrung.lower(), [])
            neu = eth.mit_versendeten(waehrung, alt)
            if len(neu) > len(alt):
                self._hist_data = {**self._hist_data, waehrung.lower(): neu}

        # Vorhandene Eintraege bleiben waehrend des Ladens sichtbar
        self._update_hist_status("Transaktionen werden geladen …")
        self._render_history(keep_scroll=True)
        threading.Thread(
            target=self._load_history, args=(slot_idx, gen), daemon=True
        ).start()

    def _update_hist_status(self, text):
        """Zeigt Status-Text über der Transaktionsliste."""
        self._hist_status_text = text
        if "history" in self._pages:
            self._hist_status.configure(text=text)

    def _load_history(self, slot_idx=None, gen=None):
        """
        Lädt Transaktionen aller Chains (Hintergrund-Thread).

        Slot-gebunden: wm wird beim Thread-Start eingefroren, die UI wird nur
        aktualisiert, wenn Slot, Wallet und Generation noch aktuell sind.
        Jede Chain erscheint, sobald sie geladen ist. Scheitert eine, bleiben
        ihre zuletzt geladenen Eintraege stehen.
        """
        if slot_idx is None:
            slot_idx = self._active_slot
        slot = self._wallet_slots[slot_idx]
        wm = slot["wm"]
        # Auch einen noch laufenden, abgeloesten Abruf uebernehmen, sonst wird die
        # Liste beim Nachladen kurz kuerzer
        old = {k: v for quelle in (slot.get("hist_data"),
                                   self._hist_data if slot_idx == self._active_slot else None)
               for k, v in (quelle or {}).items() if not k.startswith("_")}

        def _still_current():
            return (slot_idx == self._active_slot and slot["wm"] is wm
                    and (gen is None or gen == self._hist_gen))

        def _finish():
            # Lade-Flag nur zuruecksetzen, wenn keine neuere Generation laeuft
            if gen is None or gen == self._hist_gen:
                self._hist_loading = False

        def _status_cb(text):
            self._safe_after(
                0, lambda: self._update_hist_status(text) if _still_current() else None)

        def _chain_cb(chain, partial):
            if partial[chain] == old.get(chain):
                return  # unveraendert, kein Neuzeichnen noetig
            merged = {**old, **partial}

            def _show():
                if _still_current():
                    self._hist_data = merged
                    self._render_history(keep_scroll=True)
            self._safe_after(0, _show)

        data = dict(old)
        try:
            if wm:
                data.update(self._fetch_history_data(
                    wm, full=False, status_cb=_status_cb, chain_cb=_chain_cb))
                # Teilliste mit den zuletzt geladenen Eintraegen ergaenzen
                for chain in map(str.lower, data["_incomplete"]):
                    bekannt = {t.get("hash"): t for t in old.get(chain, []) if not t.get("luecke")}
                    data[chain] = [bekannt.get(t.get("hash"), t) if t.get("luecke") else t
                                   for t in data.get(chain, [])]
                    known = {t.get("hash") for t in data[chain]}
                    data[chain] += [
                        t for t in old.get(chain, []) if t.get("hash") not in known]
        except Exception as e:
            logger.error("Transaktionen konnten nicht geladen werden: %s", e, exc_info=True)
            data["_incomplete"] = ["alle Währungen"]

        def _apply():
            _finish()
            if slot["wm"] is wm:
                slot["hist_data"] = data
            if not _still_current():
                return
            self._hist_data = data
            incomplete = data.get("_incomplete")
            self._update_hist_status(
                "Liste unvollständig, Abruf fehlgeschlagen für: "
                + ", ".join(incomplete) + ". Bitte Netzwerk prüfen und neu laden."
                if incomplete else "")
            self._render_history(keep_scroll=True)

        self._safe_after(0, _apply)
        if getattr(wm, "eth", None):
            for tx in wm.eth.neue_fehlschlaege():
                self._safe_after(0, lambda t=tx: self._show_error(
                    f"Deine Sendung über {zahl_genau(t['value'])} {t['symbol']} ist nicht angekommen. "
                    f"{t['fehlschlag']}. Eine Netzwerkgebühr kann trotzdem angefallen sein."))

    # Anzeige-Limits (v0.9.8: 200 statt 20 – TronGrid liefert je Seite bis zu
    # 200; bei 20 fehlten aeltere Buchungen bzw. TRX-Transfers, wenn die
    # letzten 20 Konto-Eintraege USDT-Transfers waren). Export: alle Seiten.
    HISTORY_DISPLAY_LIMIT = 200

    def _fetch_history_data(self, wm, full: bool = False, status_cb=None,
                            chain_cb=None) -> dict:
        """
        Laedt die Transaktionen aller Chains fuer ein Wallet (Worker-Thread).

        Args:
            wm: WalletManager des Slots (eingefroren beim Thread-Start)
            full: True = alle Seiten laden (Export), False = Anzeige-Limit
            status_cb: optionaler Callback(text) fuer Fortschrittsmeldungen
            chain_cb: optionaler Callback(chain, bisherige Daten) je Chain

        Returns:
            {chain: [tx, ...], "_incomplete": [chain, ...]}
            "_incomplete" listet Chains, deren Abruf Fehler hatte, damit die
            GUI eine Teilliste nicht als vollstaendig ausgibt. Gescheiterte
            Chains fehlen im Ergebnis.
        """
        limit = None if full else self.HISTORY_DISPLAY_LIMIT
        data = {}
        incomplete = []

        def _say(text):
            if status_cb:
                try:
                    status_cb(text)
                except Exception:
                    pass

        def _load(chain, label, fn):
            """Laedt eine Chain. Ein Fehler betrifft nur diese Chain."""
            _say(f"⏳ Lade {label}-Transaktionen...")
            try:
                txs = fn()
                if not isinstance(txs, list):
                    raise ValueError(f"unerwartete Antwort: {type(txs).__name__}")
            except Exception as e:
                logger.warning("%s-Transaktionen nicht abrufbar: %s", label, e)
                incomplete.append(label)
                return
            data[chain] = txs
            if chain_cb and label not in incomplete:
                chain_cb(chain, dict(data))

        def _load_doi():
            raw_list = wm.doi.get_history()
            if not isinstance(raw_list, list):
                raise ValueError("keine DOI-History erhalten")
            try:
                self._block_heights["doi"] = wm.doi.electrum.get_tip()["height"]
            except Exception as e:
                logger.debug("Blockhoehe nicht abrufbar: %s", e)
            _say(f"⏳ Lade DOI-Beträge ({len(raw_list)} TXs)...")
            txs = self._enrich_doi_history(
                wm, raw_list, max_txs=None if full else self.HISTORY_DISPLAY_LIMIT)

            if not getattr(wm.doi, "last_history_complete", True) or any(t.get("luecke") for t in txs):
                incomplete.append("DOI")

            # Reconcile: TXs ohne ermittelten Betrag als Platzhalter behalten
            known = {t.get("hash") or t.get("tx_hash", "") for t in txs}
            for raw in raw_list:
                tx_hash = raw.get("tx_hash", "")
                if tx_hash and tx_hash not in known:
                    txs.append({
                        "hash": tx_hash, "direction": "unknown", "value": 0,
                        "symbol": "DOI", "timestamp": 0, "from": "", "to": "",
                        "block": raw.get("height", 0),
                    })
            return txs

        # DOI zuerst: Hauptwaehrung des Wallets. Fremde Dienste (TronGrid,
        # Routescan) duerfen sie nicht aufhalten.
        if wm.doi:
            _load("doi", "DOI", _load_doi)
        if wm.tron:
            _load("trx", "TRX", lambda: wm.tron.get_history(limit=limit))
            _load("usdt", "USDT", lambda: wm.tron.get_usdt_history(limit=limit))
        if wm.eth:
            _load("wdoi", "wDOI", lambda: wm.eth.get_wdoi_history(limit=limit))
            _load("eth", "ETH", lambda: wm.eth.get_eth_history(limit=limit))
            # Sonst bliebe die Zahl der Bestaetigungen auf dem Stand vom Oeffnen stehen
            self._block_heights["eth"] = max(self._block_heights.get("eth", 0),
                                             getattr(wm.eth, "letzter_block", 0))

        data["_incomplete"] = incomplete
        return data

    def _enrich_doi_history(self, wm, raw_history: list, max_txs: int = 200) -> list:
        """
        Reichert DOI-Transaktionen mit Beträgen an via ElectrumX get_transaction.

        Für jede TX wird die volle Transaktion geladen und der Netto-Betrag
        für unsere Wallet-Adressen berechnet (Outputs - Inputs). Fehlt dafür
        etwas, bleibt der Betrag offen ("luecke"): Ein halb gerechneter Betrag
        sähe aus wie ein Eingang, obwohl es eine Zahlung war.
        """
        fetch = self._find_doi_tx_fetch(wm)
        our_addrs = self._collect_doi_addresses(wm, raw_history)
        if not fetch or not our_addrs:
            return [{**e, "luecke": True} for e in raw_history]

        # Persistenter In-Memory-Cache (txid → verbose dict): bestaetigte TXs
        # sind unveraenderlich, der 60s-Auto-Refresh muss sie nicht neu laden.
        tx_cache = self._tx_cache
        fehler = 0

        def _laden(txid):
            nonlocal fehler
            if txid in tx_cache:
                return tx_cache[txid]
            # Bei Verbindungsfehlern einmal wiederholen. Antwortet der Server gar nicht
            # mehr, nicht bei jeder weiteren Transaktion erneut auf ihn warten.
            while fehler < 4:
                try:
                    tx = fetch(txid)
                except OSError as e:
                    logger.debug("DOI-TX %s nicht abrufbar: %s", txid[:16], e)
                    fehler += 1
                    if fehler % 2:
                        continue
                    break
                fehler = 0
                if isinstance(tx, dict) and "vout" in tx:
                    # Unbestaetigte aendern sich noch (blocktime kommt spaeter)
                    if tx.get("blocktime"):
                        tx_cache[txid] = tx
                    return tx
                break
            raise LookupError(f"{txid} nicht abrufbar")

        def _unser(vout):
            """Betrag eines Ausgangs, wenn er an eine eigene Adresse geht."""
            spk = vout.get("scriptPubKey", {})
            adressen = spk.get("addresses") or [spk.get("address")]
            return float(vout.get("value", 0)) if any(a in our_addrs for a in adressen) else 0.0

        enriched = []
        for entry in sorted(raw_history, key=lambda x: x.get("height", 0), reverse=True)[:max_txs]:
            tx_hash = entry.get("tx_hash", entry.get("txid", ""))
            if not tx_hash:
                continue
            zeile = {"hash": tx_hash, "direction": "unknown", "value": 0, "symbol": "DOI",
                     "timestamp": 0, "from": "", "to": "", "block": entry.get("height", 0)}
            try:
                tx = _laden(tx_hash)
                zeile["timestamp"] = tx.get("time", tx.get("blocktime", 0))
                net = sum(map(_unser, tx["vout"])) - sum(
                    _unser(_laden(vin["txid"])["vout"][vin.get("vout", 0)])
                    for vin in tx.get("vin", []) if vin.get("txid"))  # ohne txid: Coinbase
                if abs(net) < 0.00000001:
                    continue  # Kein relevanter Transfer
                zeile.update(direction="received" if net > 0 else "sent", value=abs(net))
            except Exception as e:
                logger.debug("DOI-Betrag offen bei %s: %s", tx_hash[:16], e)
                zeile["luecke"] = True
            enriched.append(zeile)
        return enriched if enriched else raw_history

    def _find_doi_tx_fetch(self, wm):
        """Findet die beste Methode um DOI-Transaktionen per Hash zu laden."""
        doi = wm.doi

        # ── Versuch 1: Direkt auf dem DOI-Wallet ──
        if hasattr(doi, "get_transaction"):
            logger.debug("DOI-Enrich: Verwende doi.get_transaction()")
            return lambda h: doi.get_transaction(h)

        # ── Versuch 2: ElectrumX-Client suchen ──
        electrumx = None
        # Priorität: electrumx > electrum > client > server > _electrumx > _client
        for attr in ("electrumx", "electrum", "client", "server", "_electrumx",
                      "_client", "rpc", "network"):
            obj = getattr(doi, attr, None)
            if obj is None:
                continue
            # Dicts überspringen (z.B. network={host, port} Config)
            if isinstance(obj, dict):
                logger.debug(f"DOI-Enrich: '{attr}' ist ein Dict (Config), überspringe")
                continue
            electrumx = obj
            logger.debug(f"DOI-Enrich: ElectrumX-Client via doi.{attr}")
            break

        if electrumx:
            # Alle bekannten Methoden-Signaturen testen
            for method_name in ("get_transaction", "call", "_call", "request",
                                "send_request", "synchronous_get"):
                fn = getattr(electrumx, method_name, None)
                if not fn or not callable(fn):
                    continue
                logger.debug(f"DOI-Enrich: Verwende electrumx.{method_name}()")
                if method_name == "get_transaction":
                    return lambda h, _fn=fn: _fn(h, verbose=True)
                else:
                    return lambda h, _fn=fn: _fn("blockchain.transaction.get", [h, True])

            # Kein bekannter Methodenname → alle callable Attribute zeigen
            callables = [m for m in dir(electrumx) if not m.startswith('_')
                         and callable(getattr(electrumx, m, None))]
            logger.debug(f"DOI-Enrich: Callable methods auf Client: {callables}")

        # ── Versuch 3: Direkte JSON-RPC über TCP/SSL ──
        host, port = None, None

        # Aus network-Dict lesen (häufig: {host: ..., port: ...})
        net_dict = getattr(doi, "network", None)
        if isinstance(net_dict, dict):
            host = net_dict.get("host", net_dict.get("server", None))
            port = net_dict.get("port", net_dict.get("ssl_port",
                   net_dict.get("tcp_port", None)))
            if host:
                logger.debug(f"DOI-Enrich: Host/Port aus network-Dict: {host}:{port}")

        # Fallback: Attribute auf doi oder electrumx
        if not host:
            for obj in (doi, electrumx):
                if not obj:
                    continue
                host = getattr(obj, "_host", None) or getattr(obj, "host", None)
                port = getattr(obj, "_port", None) or getattr(obj, "port", None)
                if host:
                    break

        if host and port:
            logger.debug(f"DOI-Enrich: Verwende direkten JSON-RPC → {host}:{port}")

            # Gepinnte Fingerprints analog src/wallet/electrumx_client.py
            # (per-Host-Dict bevorzugt, Legacy-Liste gilt fuer alle Hosts).
            _net_cfg = net_dict if isinstance(net_dict, dict) else {}

            def _pinned_for_host(h):
                pinned = _net_cfg.get("ssl_pinned_fingerprints") or {}
                fps = (pinned.get(h) or []) if isinstance(pinned, dict) else pinned
                return {str(fp).lower().replace(":", "").replace(" ", "")
                        for fp in fps}

            def _wrap_tls(_host, _port):
                """
                TLS-Verbindung mit echter Validierung:
                  1. Strikte CA-/Hostname-Pruefung (certifi/System-CAs).
                  2. Nur bei Zertifikatsfehler: Fingerprint-Pinning wie im
                     ElectrumXClient. NIEMALS blind jedes Zertifikat akzeptieren.
                """
                import socket
                import ssl as _ssl
                import hashlib as _hashlib

                raw = socket.create_connection((_host, _port), timeout=10)
                try:
                    _cafile = _ca_bundle_path()
                    if _cafile:
                        ctx = _ssl.create_default_context(cafile=_cafile)
                    else:
                        ctx = _ssl.create_default_context()
                    return ctx.wrap_socket(raw, server_hostname=_host)
                except _ssl.SSLCertVerificationError:
                    try:
                        raw.close()
                    except Exception:
                        pass
                    pinned = _pinned_for_host(_host)
                    if not pinned:
                        raise  # Kein Pinning konfiguriert → Fehler durchreichen

                # Fallback: Pinning (self-signed Zertifikate). Identitaet wird
                # ueber den SHA-256 Fingerprint des DER-Zertifikats geprueft.
                raw = socket.create_connection((_host, _port), timeout=10)
                ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = _ssl.CERT_NONE
                tls = ctx.wrap_socket(raw, server_hostname=_host)
                der_cert = tls.getpeercert(binary_form=True)
                actual = _hashlib.sha256(der_cert or b"").hexdigest()
                if actual not in pinned:
                    tls.close()
                    raise _ssl.SSLError(
                        f"Certificate-Pinning fehlgeschlagen für {_host}: "
                        f"Fingerprint nicht in ssl_pinned_fingerprints.")
                return tls

            def _fetch_direct(tx_hash, _host=host, _port=int(port)):
                import socket
                import json as _json
                if _port in (50002, 51002):
                    sock = _wrap_tls(_host, _port)
                else:
                    sock = socket.create_connection((_host, _port), timeout=10)
                try:
                    req = _json.dumps({
                        "jsonrpc": "2.0",
                        "method": "blockchain.transaction.get",
                        "params": [tx_hash, True],
                        "id": 1
                    }) + "\n"
                    sock.sendall(req.encode())
                    data = b""
                    while b"\n" not in data:
                        chunk = sock.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                    resp = _json.loads(data.decode().strip())
                    return resp.get("result", resp)
                finally:
                    sock.close()

            return _fetch_direct

        # Nichts gefunden – ausführliches Debug
        logger.debug("DOI-Enrich: Keine TX-Fetch-Methode gefunden!")
        doi_attrs = [a for a in dir(doi) if not a.startswith('__')]
        logger.debug(f"DOI attrs: {doi_attrs}")
        if electrumx:
            ex_attrs = [a for a in dir(electrumx) if not a.startswith('__')]
            logger.debug(f"ElectrumX attrs: {ex_attrs}")
        if isinstance(net_dict, dict):
            logger.debug(f"network dict keys: {list(net_dict.keys())}")
            logger.debug(f"network dict: {net_dict}")
        return None

    def _collect_doi_addresses(self, wm, raw_history):
        """Sammelt alle DOI-Wallet-Adressen."""
        our_addrs = set()
        doi = wm.doi

        try:
            all_addr = doi.get_all_addresses()
            if isinstance(all_addr, dict):
                for val in all_addr.values():
                    if isinstance(val, list):
                        our_addrs.update(val)
            elif isinstance(all_addr, list):
                our_addrs.update(all_addr)
        except Exception:
            pass

        if not our_addrs:
            try:
                our_addrs = set(
                    doi.get_receive_addresses() +
                    doi.get_change_addresses()
                )
            except Exception:
                pass

        if not our_addrs:
            try:
                sm = doi.seed_manager
                for i in range(20):
                    try:
                        our_addrs.add(sm.get_receive_address(i))
                    except Exception:
                        break
                for i in range(20):
                    try:
                        our_addrs.add(sm.get_change_address(i))
                    except Exception:
                        break
            except Exception:
                pass

        if not our_addrs:
            for entry in raw_history:
                for a in entry.get("addresses", []):
                    our_addrs.add(a)

        return our_addrs

    def _render_history(self, keep_scroll=False):
        """Transaktionsliste anzeigen."""
        if "history" not in self._pages:
            return
        chain_filter = self._hist_filter.get()

        # Alle Transaktionen sammeln und normalisieren
        all_txs = []
        for chain, txs in self._hist_data.items():
            if chain.startswith("_") or not isinstance(txs, list):
                continue
            if chain_filter != "Alle" and chain.lower() != chain_filter.lower():
                continue
            all_txs.extend(n for n in (self._normalize_tx(tx, chain) for tx in txs) if n)

        # Kopien: die geladenen Daten bleiben fuer Export und Vergleich unveraendert.
        # Unbestaetigte ohne Zeit bekommen die aktuelle, damit sie oben stehen.
        zeilen = []
        for tx in all_txs:
            zeile = {**tx, **self._tx_beschreiben(tx)}
            if zeile["offen"] and not tx.get("timestamp"):
                zeile["timestamp"] = int(time.time())
            zeilen.append(zeile)
        # Wartende zuerst, dann nach Zeit
        zeilen.sort(key=lambda x: (x["offen"], x.get("timestamp") or 0), reverse=True)
        self._hist_liste.setzen(zeilen, self._empty_history_text(), halten=keep_scroll)

    def _tx_beschreiben(self, tx):
        """Texte einer Transaktion fuer Liste und Einzelansicht."""
        symbol_, richtung = tx.get("symbol", "?"), tx.get("direction", "unknown")
        block = tx.get("block", tx.get("height", 0)) or 0
        ts = tx.get("timestamp") or 0
        offen = not tx.get("confirmed") and block <= 0
        if offen:
            stand = "Wartet auf Bestätigung"
        else:
            hoehe = self._block_heights.get("eth" if symbol_ in ("ETH", "wDOI") else "doi", 0)
            stand = "Bestätigt"
            if not tx.get("confirmed") and hoehe > 0 and hoehe - block + 1 < 100:
                n = max(1, hoehe - block + 1)
                stand = f"{n} Bestätigung" + ("en" if n > 1 else "")
        fehlschlag = tx.get("fehlschlag")
        if fehlschlag:
            stand = fehlschlag
        kurz = stand
        if ts > 0:
            zeit = datetime.fromtimestamp(ts)
            # In der Liste steht der Tag schon in der Zwischenueberschrift
            kurz, stand = f"{zeit:%H:%M} · {stand}", f"{zeit:%d.%m.%Y, %H:%M} · {stand}"
        elif block > 0:
            kurz = stand = f"Block {block} · {stand}"

        value = tx.get("value", 0) or 0
        if value == 0 and richtung == "unknown":
            betrag = f"– {symbol_}"
        else:
            vorzeichen = {"received": "+", "sent": "−"}.get(richtung, "")
            betrag = f"{vorzeichen}{zahl(value)} {symbol_}"

        if fehlschlag:
            betrag = f"{zahl(value)} {symbol_}"  # ohne Minus: nichts uebertragen
        return {
            "titel": f"{symbol_}-Sendung gescheitert" if fehlschlag else
                     f"{tx['note']} in {symbol_}" if tx.get("note") else
                     {"received": f"{symbol_} empfangen", "sent": f"{symbol_} gesendet"}.get(
                         richtung, f"{symbol_}-Transaktion"),
            "status": stand, "kurz": kurz, "offen": offen, "betrag": betrag,
            "notiz": self._tx_notes.get(tx.get("hash", "")),
        }

    def _empty_history_text(self):
        """Text der leeren Liste: Laden und Fehler nicht als 'keine' ausgeben."""
        if self._hist_loading:
            return "Transaktionen werden geladen …"
        if not self.wm:
            return "Kein Wallet geladen."
        if self._hist_data.get("_incomplete"):
            return "Transaktionen konnten nicht vollständig geladen werden."
        return "Noch keine Transaktionen"

    def _normalize_tx(self, tx, chain, wm=None):
        """
        Normalisiert verschiedene TX-Formate in einheitliches Format.

        v0.9.8: `wm` optional – fuer den Export anderer Slots (Richtung
        TRX/USDT haengt von der Tron-Adresse des jeweiligen Wallets ab).
        """
        _wm = wm or self.wm
        try:
            # Bereits normalisiertes Format (ETH/wDOI aus RPC Event Logs)
            if "hash" in tx and "direction" in tx and "symbol" in tx:
                return tx

            # ── DOI (ElectrumX: {tx_hash, height, addresses}) ──
            if chain == "doi":
                tx_hash = tx.get("tx_hash", tx.get("txid", tx.get("hash", "")))
                height = tx.get("height", tx.get("block_height", 0))
                timestamp = tx.get("timestamp", tx.get("time", 0))
                addresses = tx.get("addresses", [])

                # ElectrumX liefert keinen Betrag – nur TX-Hash + Blockhöhe
                value = tx.get("value", tx.get("amount", None))
                if value is not None:
                    if isinstance(value, str):
                        value = float(value)
                    if abs(value) > 100000:
                        value = value / 1e8
                    direction = "received" if value >= 0 else "sent"
                    value = abs(value)
                else:
                    value = 0
                    direction = "unknown"

                return {
                    "hash": tx_hash,
                    "direction": direction,
                    "value": value,
                    "symbol": "DOI",
                    "timestamp": timestamp,
                    "to": ", ".join(addresses) if addresses else "",
                    "from": "",
                    "block": height,
                }

            # ── TRX (Tron raw_data-Format) ──
            if chain == "trx":
                tx_id = tx.get("txID", tx.get("transaction_id", ""))
                ts = tx.get("block_timestamp", tx.get("timestamp", 0))
                if ts > 1e12:
                    ts = ts / 1000

                raw_data = tx.get("raw_data", {})
                contracts = raw_data.get("contract", [])
                value = 0
                from_hex = ""
                to_hex = ""
                contract_type = ""
                for c in contracts:
                    contract_type = c.get("type", "")
                    pv = c.get("parameter", {}).get("value", {})

                    # TRC-10 Token-Transfers überspringen (asset_name vorhanden)
                    if pv.get("asset_name"):
                        return None  # Kein TRX-Transfer

                    value = pv.get("amount", 0)
                    from_hex = pv.get("owner_address", "")
                    to_hex = pv.get("to_address", "")

                # Nur TransferContract = echter TRX-Transfer
                # Alles andere (TriggerSmartContract, etc.) überspringen
                if contract_type != "TransferContract":
                    return None

                # Sun → TRX (1 TRX = 1.000.000 Sun) – immer konvertieren
                value = value / 1e6

                direction = "sent"
                addr = _wm.tron.primary_address if _wm and _wm.tron else ""
                if addr and to_hex:
                    to_b58 = self._tron_hex_to_base58(to_hex)
                    if to_b58:
                        direction = "received" if to_b58 == addr else "sent"

                return {
                    "hash": tx_id,
                    "direction": direction,
                    "value": abs(value),
                    "symbol": "TRX",
                    "timestamp": int(ts),
                    "from": from_hex,
                    "to": to_hex,
                    "block": tx.get("blockNumber", tx.get("block_number", 0)),
                    "confirmed": True,  # Abfrage mit only_confirmed
                }

            # ── USDT (TRC-20 Token-Transfer) ──
            if chain == "usdt":
                tx_id = tx.get("transaction_id", tx.get("txID", ""))
                ts = tx.get("block_timestamp", tx.get("timestamp", 0))
                if ts > 1e12:
                    ts = ts / 1000

                from_addr = tx.get("from", tx.get("transferFromAddress", ""))
                to_addr = tx.get("to", tx.get("transferToAddress", ""))
                # TronGrid liefert immer die kleinste Einheit. Eine Umrechnung nur
                # bei grossen Werten zeigte 0,05 USDT als 50.000 USDT an.
                decimals = int((tx.get("token_info") or {}).get("decimals", 6))
                value = int(tx.get("value", tx.get("amount", 0)) or 0) / 10 ** decimals

                # Fallback: aus raw_data extrahieren
                if not from_addr and not to_addr:
                    raw_data = tx.get("raw_data", {})
                    for c in raw_data.get("contract", []):
                        pv = c.get("parameter", {}).get("value", {})
                        from_addr = pv.get("owner_address", "")
                        to_addr = pv.get("to_address", "")

                direction = "sent"
                addr = _wm.tron.primary_address if _wm and _wm.tron else ""
                if addr and to_addr:
                    # to_addr kann Base58 (T...) oder Hex (41...) sein
                    if to_addr.startswith("41") and len(to_addr) == 42:
                        to_b58 = self._tron_hex_to_base58(to_addr)
                        direction = "received" if to_b58 == addr else "sent"
                    elif to_addr.startswith("T"):
                        direction = "received" if to_addr == addr else "sent"

                return {
                    "hash": tx_id,
                    "direction": direction,
                    "value": abs(value),
                    "symbol": "USDT",
                    "timestamp": int(ts),
                    "from": from_addr,
                    "to": to_addr,
                    # TRC-20-Antworten enthalten keine Blocknummer
                    "block": tx.get("blockNumber", tx.get("block_number", 0)),
                    "confirmed": True,  # Abfrage mit only_confirmed
                }

            return None
        except Exception as e:
            logger.debug(f"normalize_tx error ({chain}): {e}")
            return None

    @staticmethod
    def _tron_hex_to_base58(hex_addr: str) -> str:
        """Konvertiert Tron Hex-Adresse (41...) in Base58Check-Format (T...)."""
        import hashlib
        try:
            addr_bytes = bytes.fromhex(hex_addr)
            h1 = hashlib.sha256(addr_bytes).digest()
            h2 = hashlib.sha256(h1).digest()
            raw = addr_bytes + h2[:4]
            # Base58-Kodierung
            alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
            n = int.from_bytes(raw, "big")
            result = ""
            while n > 0:
                n, r = divmod(n, 58)
                result = alphabet[r] + result
            # Führende Null-Bytes → "1"
            for b in raw:
                if b == 0:
                    result = "1" + result
                else:
                    break
            return result
        except Exception:
            return ""

    # ── Exchange ──

    # ── Börse ──

    def _create_exchange_page(self, page):
        kopf = self._seitenkopf(page, "Börse XT.com")
        knopf(kopf, "Aktualisieren", self._refresh_exchange, "neben", "laden", 34,
              width=130).pack(side="right")
        scroll = self._scrollbereich(page)

        # Kurs
        kurs = karte(scroll)
        kurs.pack(fill="x", pady=(0, 12))
        zeile = ctk.CTkFrame(kurs, fg_color="transparent")
        zeile.pack(fill="x", padx=18, pady=(12, 0))
        self._xt_price_label = text(zeile, "1 DOI = …", 24, True)
        self._xt_price_label.pack(side="left")
        self._xt_change_label = text(zeile, "", 14, True)
        self._xt_change_label.pack(side="left", padx=14)
        self._xt_stats_label = text(kurs, "", 12, farbe=COLOR_TEXT_DIM, umbruch=True)
        self._xt_stats_label.pack(fill="x", padx=18)
        self._dw_status_label = text(kurs, "", 12, farbe=COLOR_TEXT_DIM, umbruch=True)
        self._dw_status_label.pack(fill="x", padx=18, pady=(0, 10))

        spalten = ctk.CTkFrame(scroll, fg_color="transparent")
        spalten.pack(fill="x")
        spalten.grid_columnconfigure((0, 1), weight=1, uniform="s")

        # Links: Auftrag, ohne API-Schlüssel stattdessen der Weg dorthin
        self._xt_auftrag = karte(spalten, "DOI kaufen oder verkaufen")
        self._baue_auftrag(self._xt_auftrag)
        self._xt_ohne_key = karte(
            spalten, "Handeln einrichten")
        text(self._xt_ohne_key, "Zum Handeln brauchst du ein Konto bei XT.com und dessen API-Schlüssel. "
                                "Kurse und Orderbuch siehst du auch ohne.", 13, farbe=COLOR_TEXT_DIM,
             umbruch=True).pack(fill="x", padx=18, pady=(2, 10))
        knopf(self._xt_ohne_key, "Schlüssel eintragen", lambda: self._show_page("settings"), "haupt",
              "schluessel", 40).pack(fill="x", padx=18, pady=(0, 18))

        # Rechts: Orderbuch
        buch = karte(spalten, "Orderbuch")
        buch.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self._ob_text = textfeld(buch, 290)
        self._ob_text.pack(fill="both", expand=True, padx=12, pady=(2, 12))
        self._ob_text.tag_config("verkauf", foreground=COLOR_ERROR)
        self._ob_text.tag_config("kauf", foreground=COLOR_SUCCESS)
        self._ob_text.tag_config("dim", foreground=COLOR_TEXT_DIM)

        # Eigene Aufträge und Kontostand, nur mit API-Schlüssel sichtbar
        self._xt_konto = ctk.CTkFrame(scroll, fg_color="transparent")
        self._xt_konto.grid_columnconfigure((0, 1), weight=1, uniform="s")
        offene = ctk.CTkFrame(self._xt_konto, fg_color=COLOR_CARD, corner_radius=RADIUS_CARD)
        offene.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        zeile = ctk.CTkFrame(offene, fg_color="transparent")
        zeile.pack(fill="x", padx=(18, 12), pady=(10, 2))
        text(zeile, "Offene Orders", 14, True).pack(side="left")
        knopf(zeile, "Alle stornieren", self._cancel_all_orders, "still", hoehe=28,
              width=110).pack(side="right")
        self._open_orders_text = textfeld(offene, 110)
        self._open_orders_text.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        konto = karte(self._xt_konto, "Guthaben bei XT.com")
        konto.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self._xt_balance_text = textfeld(konto, 110)
        self._xt_balance_text.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        # Preisrechner
        self._xt_rechner = karte(scroll, "Preisrechner",
                                 "Zeigt den Durchschnittspreis, den eine Menge beim aktuellen "
                                 "Orderbuch wirklich kosten oder bringen würde.")
        self._xt_rechner.pack(fill="x", pady=(12, 0))
        zeile = ctk.CTkFrame(self._xt_rechner, fg_color="transparent")
        zeile.pack(fill="x", padx=18)
        self._vwap_side = umschalter(zeile, ["Kaufen", "Verkaufen"])
        self._vwap_side.pack(side="left", padx=(0, 10))
        self._vwap_amount = feld(zeile, "Menge DOI", 140, 34)
        self._vwap_amount.pack(side="left", padx=(0, 10))
        self._vwap_amount.bind("<Return>", lambda e: self._calc_vwap())
        knopf(zeile, "Berechnen", self._calc_vwap, "neben", hoehe=34, width=100).pack(side="left")
        self._vwap_result = text(self._xt_rechner, "", 13, farbe=COLOR_TEXT_DIM,
                                 umbruch=True)
        self._vwap_result.pack(fill="x", padx=18, pady=(6, 12))
        self._zeige_boersenkonto()

    def _scrollbereich(self, page):
        scroll = ctk.CTkScrollableFrame(
            page, fg_color="transparent", corner_radius=0, scrollbar_button_color=COLOR_LINE,
            scrollbar_button_hover_color=COLOR_TEXT_DIM)
        scroll.pack(fill="both", expand=True)
        scroll.update_idletasks()  # Breite uebernehmen, bevor Inhalt dazukommt
        return scroll

    def _baue_auftrag(self, k):
        """Formular für eine Order."""
        self._order_side = umschalter(k, ["Kaufen", "Verkaufen"], lambda _: self._order_anzeigen(), 38)
        self._order_side.pack(fill="x", padx=18, pady=(6, 8))
        self._order_type = umschalter(k, ["Limit", "Markt"], lambda _: self._order_anzeigen())
        self._order_type.pack(fill="x", padx=18, pady=(0, 6))
        raster = ctk.CTkFrame(k, fg_color="transparent")
        raster.pack(fill="x", padx=18)
        raster.grid_columnconfigure((0, 1), weight=1, uniform="f")
        text(raster, "Menge in DOI", 12, farbe=COLOR_TEXT_DIM).grid(row=0, column=0, sticky="w")
        text(raster, "Preis in USDT je DOI", 12, farbe=COLOR_TEXT_DIM).grid(
            row=0, column=1, sticky="w", padx=(8, 0))
        self._order_quantity = feld(raster, "0")
        self._order_quantity.grid(row=1, column=0, sticky="ew")
        self._order_price = feld(raster, "0,00000")
        self._order_price.grid(row=1, column=1, sticky="ew", padx=(8, 0))
        for eintrag in (self._order_quantity, self._order_price):
            eintrag.bind("<KeyRelease>", lambda e: self._order_anzeigen())
        self._order_total = text(k, "", 13, farbe=COLOR_TEXT_DIM, height=24)
        self._order_total.pack(fill="x", padx=18, pady=(4, 0))
        self._order_btn = knopf(k, "", self._place_order, "haupt", hoehe=42)
        self._order_btn.pack(fill="x", padx=18, pady=(4, 4))
        self._order_status = text(k, "", 12, farbe=COLOR_TEXT_DIM, umbruch=True)
        self._order_status.pack(fill="x", padx=18, pady=(0, 10))
        self._order_anzeigen()

    def _order_anzeigen(self):
        """Knopf und Gesamtwert an die Eingaben anpassen."""
        limit = self._order_type.get() == "Limit"
        self._order_btn.configure(
            **({"state": "disabled"} if self._xt_ruht else {}), text="DOI kaufen" if self._order_side.get() == "Kaufen" else "DOI verkaufen")
        self._order_price.configure(state="normal" if limit else "disabled")
        try:
            gesamt = zahl_lesen(self._order_quantity.get()) * zahl_lesen(self._order_price.get())
            inhalt = f"Gesamt: {zahl(gesamt, 4)} USDT"
        except ValueError:
            inhalt = "Gesamt: –"
        if not limit:
            inhalt = "Zum aktuellen Marktpreis, Erlös vorher nicht bekannt"
        if self._xt_ruht:
            inhalt = "XT.com bietet den Handel mit DOI zurzeit nicht an."
        self._order_total.configure(
            text=inhalt, text_color=COLOR_WARNING if self._xt_ruht else COLOR_TEXT_DIM)

    def _zeige_boersenkonto(self):
        """Auftrag und Konto nur zeigen, wenn API-Schlüssel hinterlegt sind."""
        mit_key = bool(self.xt and self.xt.has_credentials)
        zeigen, verbergen = ((self._xt_auftrag, self._xt_ohne_key) if mit_key
                             else (self._xt_ohne_key, self._xt_auftrag))
        verbergen.grid_forget()
        zeigen.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        if mit_key:
            self._xt_konto.pack(fill="x", pady=(12, 0), before=self._xt_rechner)
        else:
            self._xt_konto.pack_forget()

    # ── Info/Settings ──

    # ── Einstellungen ──

    def _create_settings_page(self, page):
        self._seitenkopf(page, "Einstellungen")
        scroll = self._scrollbereich(page)

        def _zeile(eltern, name, hinweis):
            z = ctk.CTkFrame(eltern, fg_color="transparent")
            z.pack(fill="x", padx=18, pady=4)
            z.grid_columnconfigure(0, weight=1)
            text(z, name, 13, height=20).grid(row=0, column=0, sticky="w")
            text(z, hinweis, 12, farbe=COLOR_TEXT_DIM, height=18, justify="left",
                 wraplength=430).grid(row=1, column=0, sticky="w")
            return z

        # ── Schutz beim Senden ──
        k = karte(scroll, "Schutz beim Senden")
        k.pack(fill="x", pady=(0, 12))
        z = _zeile(k, "Tageslimit in EUR", "Warnt, wenn du an einem Tag mehr sendest. 0 schaltet es aus.")
        self._limit_entry = feld(z, "0", 110, 34)
        self._limit_entry.grid(row=0, column=1, rowspan=2)
        if self._daily_limit_eur > 0:
            self._limit_entry.insert(0, zahl(self._daily_limit_eur, 2, 0).replace("\u202f", ""))
        z = _zeile(k, "Bedenkzeit in Sekunden", "So lange kannst du eine bestätigte Sendung noch abbrechen.")
        self._undo_var = ctk.StringVar(value=str(self._undo_seconds))
        self._undo_menu = umschalter(z, ["0", "10", "30", "60"], variable=self._undo_var)
        self._undo_menu.set(str(self._undo_seconds))
        self._undo_menu.grid(row=0, column=1, rowspan=2)
        self._safety_status = self._speicherzeile(k, "Speichern", self._save_safety_ui)

        # ── Sicherung ──
        k = karte(scroll, "Sicherung")
        k.pack(fill="x", pady=(0, 12))
        z = _zeile(k, "Seed-Wörter", "Damit stellst du dein Wallet auf jedem PC wieder her.")
        knopf(z, "Anzeigen", self._show_seed_phrase, "neben", "auge", 34, width=130).grid(
            row=0, column=1, rowspan=2)
        z = _zeile(k, "Wallet-Datei", "Schreibt das Wallet neu auf die Festplatte.")
        knopf(z, "Speichern", self._save_wallet, "neben", "speichern", 34, width=130).grid(
            row=0, column=1, rowspan=2)
        self._wallet_info_label = text(k, "", 12, farbe=COLOR_TEXT_DIM, umbruch=True)
        self._wallet_info_label.pack(fill="x", padx=18, pady=(0, 8))

        # ── API-Schlüssel ──
        k = karte(scroll, "API-Schlüssel",
                  "Freiwillig. TronGrid macht Abfragen für TRX und USDT zuverlässiger, XT.com brauchst "
                  "du nur zum Handeln. Das API-Secret wird für dein Windows-Konto verschlüsselt, nach einem "
                  "Umzug auf einen anderen PC gibst du es neu ein.")
        k.pack(fill="x", pady=(0, 12))
        eintraege = []
        for name, geheim in (("TronGrid API-Key", False), ("XT.com API-Key", False),
                             ("XT.com API-Secret", True)):
            text(k, name, 12, farbe=COLOR_TEXT_DIM).pack(fill="x", padx=18)
            e = feld(k, hoehe=34, font=(MONO, 13), **({"show": "●"} if geheim else {}))
            e.pack(fill="x", padx=18, pady=(0, 6))
            eintraege.append(e)
        self._tron_api_entry, self._xt_key_entry, self._xt_secret_entry = eintraege
        self._api_status = self._speicherzeile(k, "Schlüssel speichern", self._save_api_keys)
        self._load_api_keys_into_fields()

        # ── Hilfe ──
        k = karte(scroll, "Hilfe")
        k.pack(fill="x", pady=(0, 4))
        z = _zeile(k, "Wallet-Diagnose", "Technische Einzelheiten und Tiefensuche, wenn Guthaben fehlt.")
        knopf(z, "Starten", self._show_debug_info, "neben", "suche", 34, width=130).grid(
            row=0, column=1, rowspan=2)
        z = _zeile(k, f"{APP_NAME} {APP_VERSION}", f"{COPYRIGHT} · {LICENSE_INFO}")
        knopf(z, "GitHub", self._open_github, "neben", hoehe=34, width=130).grid(
            row=0, column=1, rowspan=2)
        ctk.CTkFrame(k, height=8, fg_color="transparent").pack()

    def _speicherzeile(self, k, beschriftung, befehl):
        """Speichern-Knopf mit Rückmeldung daneben, gibt das Feld dafür zurück."""
        z = ctk.CTkFrame(k, fg_color="transparent")
        z.pack(fill="x", padx=18, pady=(6, 14))
        knopf(z, beschriftung, befehl, "haupt", width=150).pack(side="left")
        rueckmeldung = text(z, "", 13)
        rueckmeldung.pack(side="left", padx=12)
        return rueckmeldung

    def _open_github(self):
        import webbrowser
        webbrowser.open(GITHUB_URL)

    def _load_api_keys_into_fields(self):
        """Lädt gespeicherte API-Keys in die Eingabefelder."""
        config = load_config()
        tron_key = config.get("tron", {}).get("api_key", "")
        xt_key = config.get("xt_com", {}).get("api_key", "")
        xt_secret = config.get("xt_com", {}).get("api_secret", "")

        if tron_key:
            self._tron_api_entry.insert(0, tron_key)
        if xt_key:
            self._xt_key_entry.insert(0, xt_key)
        if xt_secret:
            self._xt_secret_entry.insert(0, xt_secret)
        if config.get("_hinweise"):
            self._api_status.configure(text=config["_hinweise"][0], text_color=COLOR_WARNING)

    def _save_api_keys(self):
        """Speichert API-Keys in config.yaml und aktualisiert Clients."""
        config = load_config()
        tron_key = self._tron_api_entry.get().strip()
        xt_key = self._xt_key_entry.get().strip()
        xt_secret = self._xt_secret_entry.get().strip()

        # Ein geleertes Feld loescht den gespeicherten Schluessel
        for bereich, name, wert in (("tron", "api_key", tron_key), ("xt_com", "api_key", xt_key),
                                    ("xt_com", "api_secret", xt_secret)):
            if wert or (config.get(bereich) or {}).get(name):
                config[bereich] = {**(config.get(bereich) or {}), name: wert}
        # Ein Secret von einem anderen PC laesst sich nicht lesen, das Feld ist dann leer
        if not xt_key and not xt_secret and config.get("xt_com"):
            config["xt_com"]["api_secret"] = None

        if not save_config(config):
            self._api_status.configure(text="❌ " + (
                "config.yaml ist nicht lesbar" if _konfig_fehler else "Speichern fehlgeschlagen"),
                text_color=COLOR_ERROR)
            return
        self._api_status.configure(
            text=f"{OK} Gespeichert, TronGrid gilt ab dem nächsten Start", text_color=COLOR_SUCCESS)
        # XT-Client in allen geoeffneten Wallets sofort aktualisieren
        if XTClient:
            self.xt = XTClient(api_key=xt_key, api_secret=xt_secret)
            for slot in self._wallet_slots:
                if slot["loaded"]:
                    slot["xt"] = self.xt

    # ──────────────────────────────────────
    # Startup
    # ──────────────────────────────────────

    # ── Start ──

    def _startup(self):
        """Startup-Prozess: Wallets laden mit Auto-Reload."""
        self._load_tab_config()

        self._wallets_finden()
        self._update_tab_buttons()

        # Zuvor geoeffnete Wallets wieder oeffnen, sonst Startdialog
        previous_wallets = [
            (i, s["name"], s["dat_file"]) for i, s in enumerate(self._wallet_slots)
            if s["dat_file"] and os.path.exists(s["dat_file"]) and s.get("was_loaded")]
        if previous_wallets and self._reload_wallets(previous_wallets):
            return
        if not self._open_wallet_for_slot(0, auswahl=bool(previous_wallets)):
            self._closing = True
            self.destroy()

    def _wallets_finden(self):
        """
        Traegt vorhandene Wallet-Dateien ein, wenn noch keine bekannt ist, zum
        Beispiel nach dem Umzug auf einen anderen PC ohne tab_config.json.
        """
        if any(s["dat_file"] for s in self._wallet_slots):
            return
        namen = [WALLET_FILE] + [f"wallet-{i+1}.dat" for i in range(MAX_WALLET_SLOTS)]
        for slot, name in zip(self._wallet_slots, filter(os.path.exists, namen)):
            slot["dat_file"] = name

    def _reload_wallets(self, wallets):
        """Öffnet die Wallets vom letzten Mal, fragt je Wallet das Passwort ab."""
        gemeinsam, offene = None, []
        for n, (slot_idx, wallet_name, dat_file) in enumerate(wallets):
            geladen = {}

            def _oeffnen(password, datei=dat_file, ziel=geladen):
                ziel.update(self._wallet_herstellen("load", {"path": datei, "password": password}))

            if gemeinsam is not None:
                self.conn_label.configure(text=f"Öffne {wallet_name} …")
                self.update_idletasks()
                try:
                    _oeffnen(gemeinsam)
                except Exception as e:
                    # Anderes Passwort: unten ganz normal abfragen
                    logger.debug("Gemeinsames Passwort passt nicht: %s", type(e).__name__)
            if not geladen:
                dialog = EntsperrDialog(self, wallet_name, dat_file, _oeffnen,
                                        mehrere=n + 1 < len(wallets) and gemeinsam is None)
                self.wait_window(dialog)
                if dialog.ergebnis == "anderes":
                    if offene:
                        self.after(100, self._add_wallet)
                    break
                if dialog.fuer_alle:
                    gemeinsam = dialog.passwort
            if geladen:
                self._slot_belegen(slot_idx, geladen["wm"], dat_file)
                offene.append(slot_idx)
                self._update_tab_buttons()

        if not offene:
            return False
        self._slot_aktivieren(offene[0])
        # Verbindungen fuer alle geladenen Wallets im Hintergrund
        threading.Thread(target=self._connect_all_loaded, daemon=True).start()
        return True

    def _connect_all_loaded(self):
        """Verbindet alle geladenen Wallets im Hintergrund, das angezeigte zuerst."""
        def _apply():
            # Im Main-Thread, damit ein Tab-Wechsel waehrend des Ladens
            # keinen veralteten Slot anzeigt (v0.9.6)
            active = self._wallet_slots[self._active_slot]
            self._balances = active["balances"].copy()
            self._bal_status = dict(active.get("bal_status", {}))
            self._doi_connected = active["doi_connected"]
            self._kurs_uebernehmen(active)
            self._refresh_dashboard()
            self._zeige_verbindung()
            self._empfang_auffrischen()

        def _verlauf():
            if self._current_page == "history":
                self._refresh_history_async(force=True)

        slots = [s for s in self._wallet_slots if s["loaded"] and s["wm"]]
        slots.sort(key=lambda s: s is not self._wallet_slots[self._active_slot])
        for n, slot in enumerate(slots):
            wm = slot["wm"]
            try:
                slot["doi_connected"] = bool(wm.connect_doi())
            except Exception:
                slot["doi_connected"] = False
            try:
                if wm.eth:
                    wm.connect_eth()
            except Exception:
                pass
            self._safe_after(0, _apply)

            # Salden laden (v0.9.8: gemeinsame Logik mit Status je Waehrung)
            self._load_balances(wm, slot["balances"], slot.setdefault("bal_status", {}))
            if n == 0:
                self._preis_fuer_alle()
                self._block_hoehen_laden(wm)
                self._safe_after(0, _verlauf)
            self._safe_after(0, _apply)
        self._nachsuchen(slots)

    def _nachsuchen(self, slots):
        """
        Holt Adresssuchen nach: die Tiefensuche nach dem Wiederherstellen und
        Suchen, die der Server abgebrochen hat. Läuft erst, wenn alle Salden zu
        sehen sind, und wartet nach jedem Fehlversuch länger.
        """
        offen, pause = [(s, s["wm"]) for s in slots], 30
        while not self._closing:
            bleiben = []
            for slot, wm in offen:
                if self._closing or slot["wm"] is not wm or not (wm and wm.doi and wm.doi.nachsuche_noetig):
                    continue
                neu = False
                try:
                    neu = wm.nachsuche()
                except Exception as e:
                    logger.debug("Nachsuche gescheitert: %s", e)
                if wm.doi.nachsuche_noetig:
                    bleiben.append((slot, wm))
                if neu or wm.doi.nachsuche_noetig is False:
                    self._load_balances(wm, slot["balances"], slot.setdefault("bal_status", {}))
                    slot["doi_connected"] = bool(wm.doi.electrum and wm.doi.electrum.is_connected)
                    self._safe_after(0, lambda s=slot: self._slot_anzeigen(s))
            if not bleiben:
                return
            offen = bleiben
            time.sleep(pause)
            pause = min(pause * 2, 900)

    def _slot_anzeigen(self, slot):
        """Salden eines Slots zeigen, wenn er gerade der aktive ist."""
        if slot is not self._wallet_slots[self._active_slot]:
            return
        self._balances, self._bal_status = slot["balances"].copy(), dict(slot["bal_status"])
        self._doi_connected = slot["doi_connected"]
        self._refresh_dashboard()
        self._zeige_verbindung()
        self._empfang_auffrischen()
        if self._current_page == "history":
            self._refresh_history_async(force=True)

    def _empfang_auffrischen(self):
        """Nach der Adresssuche kann die gezeigte Empfangsadresse schon benutzt sein."""
        if self._current_page == "receive":
            self._update_receive_page()

    def _preis_fuer_alle(self):
        """Holt den DOI-Kurs einmal und setzt ihn bei allen geoeffneten Wallets."""
        xt = next((s["xt"] for s in self._wallet_slots if s.get("xt")), None)
        if not xt:
            return
        try:
            kurs = xt.get_ticker()
        except Exception:
            return
        for s in self._wallet_slots:
            if s["loaded"]:
                self._kurs_merken(s, kurs)

    @staticmethod
    def _kurs_merken(slot, kurs):
        """Kurs in den Slot, bei einem veralteten auch dessen Zeitpunkt. Ohne den gilt er nicht."""
        slot["preis_alt"] = (kurs.get("stand") or 0) if kurs.get("veraltet") else 0
        slot["price_doi"] = 0.0 if kurs.get("veraltet") and not slot["preis_alt"] else kurs["price"]

    def _kurs_uebernehmen(self, slot):
        self._price_doi, self._preis_alt = slot["price_doi"], slot.get("preis_alt", 0)

    def _block_hoehen_laden(self, wm):
        """Aktuelle Blockhoehen fuer die Zahl der Bestaetigungen."""
        # v0.9.6: get_server_info()/_client.call existieren nicht in unserem Client.
        # Nutze stattdessen das in v0.9.5 ergaenzte get_tip().
        try:
            if wm.doi and wm.doi.electrum:
                h = 0
                # Primaer: get_tip (blockchain.headers.subscribe)
                try:
                    tip = wm.doi.electrum.get_tip()
                    if isinstance(tip, dict):
                        h = tip.get("height", 0)
                except Exception:
                    pass
                # Fallback: max height aus eigener TX-History
                if h <= 0:
                    hist = wm.doi.get_history()
                    if isinstance(hist, list):
                        h = max((tx.get("height", 0) for tx in hist), default=0)
                if h > 0:
                    self._block_heights["doi"] = h
        except Exception:
            pass
        try:
            if wm.eth and getattr(wm.eth, "_w3", None):
                self._block_heights["eth"] = wm.eth._w3.eth.block_number
        except Exception:
            pass

    def _connect_and_refresh(self):
        """
        Hintergrund: DOI verbinden + Salden laden.

        Slot-gebunden: Der Slot-Kontext (Index, wm, xt) wird beim Thread-Start
        eingefroren und alle Ergebnisse landen im Slot-eigenen Speicher.
        UI-Updates erfolgen nur, wenn der Slot beim Apply noch aktiv ist –
        sonst wuerde ein Tab-Wechsel waehrend des Ladens die Daten von
        Wallet A in Slot B anzeigen/speichern.
        """
        slot_idx = self._active_slot
        slot = self._wallet_slots[slot_idx]
        wm = slot["wm"]
        xt = slot.get("xt")
        if not wm:
            return

        def _update_conn():
            if slot_idx != self._active_slot:
                return
            self._doi_connected = slot["doi_connected"]
            self._zeige_verbindung()

        # DOI ElectrumX
        try:
            slot["doi_connected"] = bool(wm.connect_doi())
        except Exception:
            slot["doi_connected"] = False

        self._safe_after(0, _update_conn)

        # ETH RPC
        try:
            if wm.eth:
                wm.connect_eth()
        except Exception:
            pass

        # Verbindungsstatus nach ETH-Connect aktualisieren
        self._safe_after(0, _update_conn)

        # Salden in den Slot-eigenen Speicher laden
        self._load_balances(wm, slot["balances"], slot.setdefault("bal_status", {}))

        # DOI-Preis
        if xt:
            try:
                self._kurs_merken(slot, xt.get_ticker())
            except Exception:
                pass

        # Ergebnisse nur uebernehmen, wenn der Slot noch aktiv ist
        def _apply():
            if slot_idx != self._active_slot:
                return
            self._balances = slot["balances"].copy()
            self._bal_status = dict(slot.get("bal_status", {}))
            self._doi_connected = slot["doi_connected"]
            self._kurs_uebernehmen(slot)
            self._refresh_dashboard()
            self._empfang_auffrischen()
            if self._current_page == "history":
                self._refresh_history_async(force=True)

        self._safe_after(0, _apply)
        self._block_hoehen_laden(wm)
        self._nachsuchen([slot])

    # ──────────────────────────────────────
    # Salden
    # ──────────────────────────────────────

    def _load_balances(self, wm, balances, status=None):
        """
        Lädt Salden des uebergebenen Wallets in das uebergebene Dict.

        v0.9.8: `status` (Dict je Waehrung) wird mit "ok"/"stale"/"error"
        befuellt und zurueckgegeben; bei Fehlern bleibt der alte Wert stehen.

        Slot-gebunden (v0.9.6): wm + Ziel-Dict werden vom Aufrufer beim
        Thread-Start eingefroren, damit ein Tab-Wechsel waehrend des Ladens
        keine Salden in den falschen Slot schreibt.
        """
        if not wm:
            return {}
        if status is None:
            status = {}

        # v0.9.8: Bei Fehlern bleibt der letzte bekannte Wert stehen und der
        # Status wird auf "error"/"stale" gesetzt. Vorher blieb nach einem
        # Netzwerkfehler stillschweigend 0 stehen (Dashboard zeigte 0 DOI,
        # obwohl der Info-Dialog aus dem Cache den echten Saldo kannte).
        def _mark(chain, ok, had_value):
            if ok:
                status[chain] = "ok"
            elif had_value or status.get(chain) in ("ok", "stale"):
                status[chain] = "stale"
            else:
                status[chain] = "error"

        try:
            doi_bal = wm.doi.get_balance(force_refresh=True)
            balances["doi"] = doi_bal.get("confirmed_doi", 0)
            if doi_bal.get("complete", True):
                status["doi"] = "ok"
            else:
                # Teilweise aus dem Cache – Wert ist plausibel, aber nicht frisch
                status["doi"] = "stale"
                logger.warning("DOI-Saldo unvollstaendig: %d Adresse(n) nicht abrufbar, Adresssuche %s",
                               len(doi_bal.get("stale_addresses", [])),
                               "wird nachgeholt" if getattr(wm.doi, "nachsuche_noetig", False) else "fertig")
        except Exception as e:
            logger.warning("DOI-Saldo nicht abrufbar: %s", e)
            _mark("doi", False, status.get("doi") == "ok")

        for chain, fn in (("trx", getattr(wm.tron, "get_trx_balance", None)),
                          ("usdt", getattr(wm.tron, "get_usdt_balance", None))):
            if not fn:
                continue
            try:
                balances[chain] = fn()
                status[chain] = "ok"
            except Exception as e:
                logger.warning("%s-Saldo nicht abrufbar: %s", chain.upper(), e)
                _mark(chain, False, status.get(chain) == "ok")

        if wm.eth:
            for chain, fn in (("eth", wm.eth.get_eth_balance),
                              ("wdoi", wm.eth.get_wdoi_balance)):
                try:
                    balances[chain] = fn()
                    status[chain] = "ok"
                except Exception as e:
                    logger.warning("%s-Saldo nicht abrufbar: %s", chain.upper(), e)
                    _mark(chain, False, status.get(chain) == "ok")
        return status

    # ── Salden ──

    def _refresh_balances_async(self):
        """Salden im Hintergrund aktualisieren."""
        if not self.wm:
            return
        self._refresh_btn.configure(state="disabled", text="Lädt …")
        slot_idx = self._active_slot
        threading.Thread(target=self._do_refresh, args=(slot_idx,), daemon=True).start()

    @staticmethod
    def _tag(zeit):
        return f"{datetime.fromtimestamp(zeit):%d.%m.%Y}"

    def _wert_usdt(self, kuerzel, menge):
        """Grober Wert in USDT oder None, wenn kein Kurs bekannt ist (ETH)."""
        if kuerzel in ("DOI", "wDOI"):  # wDOI ≈ DOI-Preis
            return menge * self._price_doi if self._price_doi > 0 and not self._preis_alt else None
        return {"USDT": menge, "TRX": menge * 0.28}.get(kuerzel)

    def _do_refresh(self, slot_idx=None):
        """Hintergrund-Refresh der Salden (slot-gebunden, siehe _load_balances)."""
        if slot_idx is None:
            slot_idx = self._active_slot
        slot = self._wallet_slots[slot_idx]
        wm = slot["wm"]
        xt = slot.get("xt")
        if not wm:
            return

        self._load_balances(wm, slot["balances"], slot.setdefault("bal_status", {}))
        slot["doi_connected"] = bool(wm.doi and wm.doi.electrum and wm.doi.electrum.is_connected)
        if xt:
            try:
                self._kurs_merken(slot, xt.get_ticker())
            except Exception:
                pass

        def _apply():
            self._refresh_btn.configure(state="normal", text="Aktualisieren")
            if slot_idx != self._active_slot:
                return
            self._balances = slot["balances"].copy()
            self._bal_status = dict(slot.get("bal_status", {}))
            self._doi_connected = slot["doi_connected"]
            self._kurs_uebernehmen(slot)
            self._refresh_dashboard()
            self._zeige_verbindung()

        self._safe_after(0, _apply)

    _BAL_LABELS = {"doi": "DOI", "trx": "TRX", "usdt": "USDT", "eth": "ETH", "wdoi": "wDOI"}

    def _refresh_dashboard(self):
        """Dashboard-Anzeige aktualisieren."""
        problems, werte, geladen = [], {}, bool(self._bal_status)
        for kuerzel in WAEHRUNGEN:
            chain = kuerzel.lower()
            label, menge = self._bal_labels[chain], self._balances[chain]
            st = self._bal_status.get(chain)
            wert = self._wert_usdt(kuerzel, menge) if st != "error" else None
            if st is None:
                # Noch nicht abgefragt: keine 0 zeigen, die wie ein leeres Wallet aussieht
                label.configure(text="…" if self.wm and not geladen else "–",
                                text_color=COLOR_TEXT_DIM)
                wert = None
            elif st == "error":
                # Noch nie erfolgreich abgerufen: keinen falschen 0-Wert zeigen
                label.configure(text="–", text_color=COLOR_TEXT_DIM)
                problems.append(f"{kuerzel}: nicht abrufbar")
            elif st == "stale":
                label.configure(text=f"{zahl(menge)} {kuerzel}", text_color=COLOR_WARNING)
                problems.append(f"{kuerzel}: letzter bekannter Stand")
            else:
                label.configure(text=f"{zahl(menge)} {kuerzel}", text_color=COLOR_TEXT)
            if wert is not None:
                werte[kuerzel] = wert
            self._wert_labels[chain].configure(
                text=f"≈ {zahl(wert, 2)} USDT" if wert and kuerzel != "USDT" else "")

        if problems:
            self._bal_warn_label.configure(
                text="Saldo-Abruf unvollständig. " + ", ".join(problems)
                     + ". Bitte Netzwerk prüfen und „Aktualisieren“ drücken.")
            self._bal_warn_label.pack(fill="x", pady=(8, 0), before=self._guthaben)
        else:
            self._bal_warn_label.pack_forget()

        # Summe nur, wenn der DOI-Kurs und alle beteiligten Salden bekannt sind
        if all(k in werte for k in ("DOI", "wDOI", "TRX", "USDT")):
            self._total_label.configure(text=f"≈ {zahl(sum(werte.values()), 2)} USDT")
            self._price_label.configure(
                text=f"1 DOI = {zahl(self._price_doi, 6)} USDT"
                     + (" · ohne ETH" if self._balances["eth"] > 0 else ""))
        else:
            laedt = self.wm and not geladen
            self._total_label.configure(text="…" if laedt else "–")
            self._price_label.configure(
                text="Guthaben werden geladen" if laedt else "" if not self.wm else
                "DOI-Kurs nicht verfügbar" if not self._price_doi > 0 else
                f"DOI-Kurs veraltet ({self._tag(self._preis_alt)})" if self._preis_alt else "Nicht alle Salden bekannt")

        # Send-Seite auch aktualisieren
        if "send" in self._pages:
            self._on_chain_select(self._send_chain.get())

    def _update_addresses(self):
        """Adressen-Labels aktualisieren."""
        if self.wm:
            for chain, label in self._addr_labels.items():
                label.configure(text=self.wm.primary_addresses.get(chain, "–"))

    def _rueckfrage(self, titel, inhalt, ja, nein="Abbrechen", hinweis=None):
        """Warnfrage mit zwei Knöpfen. True nur bei ausdrücklichem Ja."""
        dialog = Dialogfenster(self, titel, 460)
        antwort = []
        dialog.kopf(titel, hinweis, COLOR_WARNING)
        text(dialog, inhalt, 13, justify="left", wraplength=404).pack(fill="x", padx=28, pady=(4, 0))
        dialog.knopfzeile((ja, lambda: (antwort.append(True), dialog.destroy()), "gefahr"),
                          (nein, dialog.destroy, "neben"))
        dialog.fertig()
        self.wait_window(dialog)
        return bool(antwort)

    # ──────────────────────────────────────
    # Senden
    # ──────────────────────────────────────

    def _do_send(self):
        """Transaktion senden."""
        if self._send_in_progress or self._send_vorbereitung:
            return  # Eingabetaste waehrend einer laufenden Sendung
        self._send_kopieren.pack_forget()
        chain = self._send_chain.get()
        addr = self._send_addr.get().strip()
        amount_str = self._send_amount.get().strip()

        # Validierung
        if not addr:
            self._send_status.configure(text="❌ Bitte die Empfängeradresse eingeben", text_color=COLOR_ERROR)
            return

        if chain == "DOI":
            if not validate_doi_address(addr, bech32_hrp="dc"):
                self._send_status.configure(text="❌ Das ist keine gültige DOI-Adresse", text_color=COLOR_ERROR)
                return
        elif chain in ("ETH", "wDOI"):
            if not validate_eth_address(addr):
                self._send_status.configure(text="❌ Das ist keine gültige Ethereum-Adresse", text_color=COLOR_ERROR)
                return
        else:
            if not validate_tron_address(addr):
                self._send_status.configure(text="❌ Das ist keine gültige Tron-Adresse", text_color=COLOR_ERROR)
                return

        gesperrt = empfaenger_gesperrt(chain, addr)
        if gesperrt:
            self._send_status.configure(text=f"❌ {gesperrt}", text_color=COLOR_ERROR)
            return

        try:
            amount = zahl_lesen(amount_str)
            if amount <= 0:
                raise ValueError
        except ValueError:
            self._send_status.configure(text="❌ Bitte einen Betrag größer als 0 eingeben", text_color=COLOR_ERROR)
            return

        # Saldo prüfen
        bal = self._balances.get(chain.lower(), 0)
        if amount > bal:
            self._send_status.configure(text="❌ Das Guthaben reicht nicht", text_color=COLOR_ERROR)
            return

        # Slot-Kontext einfrieren – ein Tab-Wechsel waehrend des Sendens darf
        # weder das falsche Wallet benutzen noch fremde Slots ueberschreiben.
        slot_idx = self._active_slot
        wm = self._wallet_slots[slot_idx]["wm"] or self.wm
        if not wm:
            return
        self._send_vorbereitung = True
        self._send_btn.configure(state="disabled", text="Gebühr wird berechnet …")
        self._send_status.configure(text="")

        def _vorbereiten():
            angaben = fehler = unklar = None
            try:
                angaben = wm.versand_vorbereiten(chain, addr, amount)
            except VersandUnklar as e:
                unklar = e
            except Exception as e:
                fehler = str(e) or type(e).__name__

            def _weiter():
                try:
                    if fehler:
                        self._send_status.configure(text=f"❌ {fehler}", text_color=COLOR_ERROR)
                    elif unklar:
                        self._versand_ungeklaert(wm, chain, unklar)
                    elif slot_idx != self._active_slot:
                        self._send_status.configure(text="Abgebrochen, nichts gesendet",
                                                    text_color=COLOR_TEXT_DIM)
                    else:
                        self._versand_bestaetigen(slot_idx, wm, chain, addr, amount, amount_str, angaben)
                finally:
                    self._send_vorbereitung = False
                    if not self._send_in_progress:
                        self._send_btn.configure(state="normal", text="Prüfen und senden")
            self._safe_after(0, _weiter)

        threading.Thread(target=_vorbereiten, daemon=True).start()

    def _versand_ungeklaert(self, wm, chain, unklar):
        """Dieselbe Sendung blieb vorhin ohne Antwort: genau sie wiederholen, nie eine zweite."""
        txid = unklar.txid
        self._send_status.configure(text=f"⚠ {unklar}", text_color=COLOR_WARNING)
        self._send_kopieren.configure(command=lambda: self._copy_to_clipboard(txid))
        self._send_kopieren.pack(anchor="w", pady=(6, 0))
        # DOI wiederholt nach einer Wartezeit von selbst dieselbe Sendung
        if chain == "DOI" or not self._rueckfrage(
                "Sendung noch ungeklärt",
                "Dieselbe Sendung ging vorhin hinaus, das Netz kennt sie aber noch nicht.\n\n"
                "Genau diese Sendung noch einmal übertragen? Doppelt gezahlt wird dabei nicht.",
                "Erneut übertragen"):
            return
        self._send_in_progress = True
        self._send_btn.configure(state="disabled", text="Wird gesendet …")

        def _uebertragen():
            try:
                wm.erneut_uebertragen(chain, txid)
                inhalt, farbe = f"{OK} Übertragen\nTransaktions-ID: {shorten_addr(txid, 12)}", COLOR_SUCCESS
            except Exception as e:
                inhalt, farbe = f"⚠ {e}", COLOR_WARNING
            self._send_in_progress = False

            def _fertig():
                self._send_status.configure(text=inhalt, text_color=farbe)
                self._send_btn.configure(state="normal", text="Prüfen und senden")
            self._safe_after(0, _fertig)

        threading.Thread(target=_uebertragen, daemon=True).start()

    def _versand_bestaetigen(self, slot_idx, wm, chain, addr, amount, amount_str, angaben):
        """Gebühr zeigen, Passwort und Schutzregeln prüfen, dann senden."""
        def _abgebrochen():
            self._send_status.configure(text="Abgebrochen, nichts gesendet", text_color=COLOR_TEXT_DIM)

        gebuehr, waehrung = angaben["gebuehr"], angaben["waehrung"]
        max_gebuehr = angaben["hoechstens"]
        kosten = (f"Netzwerkgebühr: etwa {zahl_genau(gebuehr)} {waehrung}, höchstens "
                  f"{zahl_genau(max_gebuehr)} {waehrung}" if angaben.get("geschaetzt") else
                  f"Netzwerkgebühr: {zahl_genau(gebuehr)} {waehrung}")
        if angaben.get("hoch") and not self._rueckfrage(
                "Ungewöhnlich hohe Gebühr", kosten + "." + (
                    "\n\nMeist wird es nach einigen Stunden billiger." if waehrung == "ETH" else ""),
                "Trotzdem weiter"):
            return _abgebrochen()

        # Bestätigung
        dialog = PasswordConfirmDialog(
            self,
            title="Transaktion bestätigen",
            message="\n\n".join([
                f"Du sendest {zahl_genau(amount)} {chain} an diese Adresse. "
                "Bitte vergleiche sie vollständig, eine Sendung lässt sich nicht zurückholen.",
                kosten, *(f"Achtung: {h}" for h in angaben.get("hinweise", ()))]),
            detail=group_addr(addr),
        )
        pw = dialog.get_input()
        if not pw:
            return _abgebrochen()

        # Passwort WIRKLICH verifizieren – vorher autorisierte jede beliebige
        # nicht-leere Eingabe die Transaktion!
        if not wm.verify_password(pw):
            self._send_status.configure(text="❌ Falsches Passwort", text_color=COLOR_ERROR)
            return

        # Tageslimit pruefen (nur Pruefung – verbucht wird erst nach Erfolg)
        # Eine reine Wiederholung ist schon verbucht
        if angaben.get("wiederholt") not in self._verbucht and not self._check_daily_limit(amount, chain):
            return _abgebrochen()
        eur_value = self._estimate_eur_value(amount, chain)

        # Undo-Timer
        if not self._show_undo_countdown(chain, addr, amount):
            return _abgebrochen()

        # Senden
        self._send_btn.configure(state="disabled", text="Wird gesendet …")
        self._send_status.configure(text="")
        slot = self._wallet_slots[slot_idx]
        self._send_in_progress = True

        def _send_thread():
            unklar = None
            try:
                try:
                    result = wm.send(chain, addr, amount, max_gebuehr=max_gebuehr)
                    # TronGrid liefert den Schluessel als "txID"
                    tx_id = result.get("txid") or result.get("txID") or "N/A"
                except VersandUnklar as e:
                    # Kann angekommen sein: behandeln wie gesendet, aber deutlich warnen
                    unklar, tx_id = str(e), e.txid

                def _gesendet():
                    self._send_status.configure(
                        text=f"⚠ {unklar}" if unklar else
                             f"{OK} Gesendet: {zahl_genau(amount)} {chain}\nTransaktions-ID: "
                             f"{shorten_addr(tx_id, 12)}",
                        text_color=COLOR_WARNING if unklar else COLOR_SUCCESS)
                    self._send_kopieren.configure(command=lambda: self._copy_to_clipboard(tx_id))
                    self._send_kopieren.pack(anchor="w", pady=(6, 0))
                    # Felder leeren, damit dieselbe Sendung nicht versehentlich
                    # noch einmal hinausgeht. Schon Neues bleibt stehen.
                    if self._send_addr.get().strip() == addr and self._send_amount.get().strip() == amount_str:
                        self._send_addr.delete(0, "end")
                        self._send_amount.delete(0, "end")
                        self._pruefe_eingabe()

                self._safe_after(0, _gesendet)
                # Tageslimit erst NACH dem Senden verbuchen –
                # Abbrueche/Fehler duerfen das Limit nicht verbrauchen. Wird eine ungeklaerte
                # Sendung nur wiederholt, steht sie schon drin.
                if eur_value is not None and tx_id not in self._verbucht:
                    self._verbucht.add(tx_id)
                    self._safe_after(0, lambda: self._add_daily_send(eur_value))
                # Salden aktualisieren (in den Slot-eigenen Speicher)
                self._load_balances(wm, slot["balances"], slot.setdefault("bal_status", {}))

                def _apply_balances():
                    if slot_idx != self._active_slot:
                        return
                    self._balances = slot["balances"].copy()
                    self._bal_status = dict(slot.get("bal_status", {}))
                    self._refresh_dashboard()

                self._safe_after(500, _apply_balances)
                # v0.9.6: History async neu laden – damit die soeben gesendete
                # Tx in der Transaktionsliste als unbestätigt erscheint
                def _refresh_hist():
                    if slot_idx == self._active_slot:
                        self._refresh_history_async(force=True)
                self._safe_after(800, _refresh_hist)
            except Exception as e:
                # 'e' wird nach dem except-Block geloescht – fuer das deferred
                # Lambda muss die Meldung vorher gebunden werden (NameError-Fix).
                msg = str(e)
                self._safe_after(0, lambda m=msg: self._send_status.configure(
                    text=f"❌ {m}", text_color=COLOR_ERROR,
                ))
            finally:
                self._send_in_progress = False
                self._safe_after(0, lambda: self._send_btn.configure(
                    state="normal", text="Prüfen und senden"))

        threading.Thread(target=_send_thread, daemon=True).start()

    # ──────────────────────────────────────
    # Exchange
    # ──────────────────────────────────────

    def _refresh_exchange(self):
        self._zeige_boersenkonto()
        if not self.xt:
            self._xt_price_label.configure(text="Börse nicht verfügbar")
            return

        threading.Thread(target=self._load_exchange_data, daemon=True).start()

    def _load_exchange_data(self):
        """Lädt Kurs, Orderbuch und Konto (Hintergrund-Thread)."""
        xt = self.xt

        def _zeigen(funktion):
            self._safe_after(0, funktion)

        def _handel(gelistet):
            # None: nicht feststellbar
            if gelistet is not None:
                if self._xt_ruht and gelistet and not self._order_laeuft:
                    self._order_btn.configure(state="normal")
                self._xt_ruht = not gelistet
            self._order_anzeigen()

        try:
            t = xt.get_ticker()
            t24 = xt.get_ticker_24h()
            ob = xt.get_orderbook(limit=8)
        except Exception as e:
            logger.debug("Boerse nicht abrufbar: %s", e, exc_info=True)
            msg = str(e)

            def _fehler():
                self._xt_price_label.configure(text="Kurs nicht abrufbar")
                self._xt_change_label.configure(text="")
                self._xt_stats_label.configure(text=msg)
            _zeigen(_fehler)
            gelistet = xt.ist_gelistet()
            _zeigen(lambda: _handel(gelistet))
            return

        def _kurs():
            plus = t24["change_pct"] >= 0
            self._xt_price_label.configure(text=f"1 DOI = {zahl(t['price'], 6)} USDT")
            if t.get("veraltet"):
                self._xt_change_label.configure(
                    text=f"Letzter Kurs vom {self._tag(t['stand'])}" if t.get("stand") else
                         "Kurs veraltet", text_color=COLOR_WARNING)
            else:
                self._xt_change_label.configure(
                    text=f"{'+' if plus else '−'}{zahl(abs(t24['change_pct']), 2)} %",
                    text_color=COLOR_SUCCESS if plus else COLOR_ERROR)
            self._order_anzeigen()
            self._xt_stats_label.configure(
                text=f"24 Stunden: Hoch {zahl(t24['high'], 6)} · Tief {zahl(t24['low'], 6)} · "
                     f"Umsatz {zahl(t24['volume'], 0)} DOI")
            textfeld_setzen(self._ob_text, self._orderbuch_zeilen(ob))
        _zeigen(_kurs)
        gelistet = xt.ist_gelistet()
        _zeigen(lambda: _handel(gelistet))

        if xt.has_credentials:
            try:
                konto = [f"{b['currency'].upper():<6}{zahl(b['available'], 6):>18}"
                         + (f"  (gesperrt {zahl(b['frozen'], 6)})" if b.get("frozen", 0) > 0 else "")
                         for b in xt.get_balances() if b["available"] > 0 or b.get("frozen", 0) > 0]
                konto = konto or ["Kein Guthaben bei XT.com."]
            except Exception as e:
                konto = [f"Nicht abrufbar: {e}"]
            _zeigen(lambda: textfeld_setzen(self._xt_balance_text, konto))
            try:
                orders = [
                    (f"{'Kauf' if o.get('side', '').upper() == 'BUY' else 'Verkauf':<8}"
                     f"{zahl(float(o.get('quantity', 0)), 2):>12} zu {zahl(float(o.get('price', 0)), 6)}",
                     None) for o in xt.get_open_orders()]
                orders = orders or ["Keine offenen Orders."]
            except Exception as e:
                orders = [f"Nicht abrufbar: {e}"]
            _zeigen(lambda: textfeld_setzen(self._open_orders_text, orders))

        # Ein- und Auszahlung bei der Boerse
        try:
            teile = []
            for currency in ("doi", "usdt"):
                chains = (xt.get_currency_info(currency) or {}).get("chains", [])
                ein, aus = any(c["deposit"] for c in chains), any(c["withdraw"] for c in chains)
                teile.append(f"{currency.upper()}: Einzahlung {'offen' if ein else 'gesperrt'}, "
                             f"Auszahlung {'offen' if aus else 'gesperrt'}")
            dw_text = " · ".join(teile)
        except Exception:
            dw_text = "Status der Ein- und Auszahlungen nicht verfügbar"
        _zeigen(lambda: self._dw_status_label.configure(text=dw_text))

    @staticmethod
    def _orderbuch_zeilen(ob):
        """Orderbuch: Verkaufsangebote oben, Kaufgebote unten, je mit Summe ab dem Spread."""
        def _seite(eintraege, marke):
            summe, zeilen = 0, []
            for e in eintraege[:6]:
                summe += e["quantity"]
                zeilen.append((f"{zahl(e['price'], 6, 6):>9}{zahl(e['quantity'], 0):>12}"
                               f"{zahl(summe, 0):>12}", marke))
            return zeilen

        if not ob["asks"] and not ob["bids"]:
            return ["Das Orderbuch ist leer."]
        return ([(f"{'Preis':>9}{'Menge DOI':>12}{'Summe':>12}", "dim")]
                + _seite(ob["asks"], "verkauf")[::-1]
                + [(f"  Abstand {zahl(ob['spread_pct'], 2)} %", "dim")]
                + _seite(ob["bids"], "kauf"))

    def _calc_vwap(self):
        """Durchschnittspreis fuer eine Menge aus dem Orderbuch."""
        if not self.xt:
            return
        try:
            qty = zahl_lesen(self._vwap_amount.get())
            if not qty > 0:
                raise ValueError
        except ValueError:
            self._vwap_result.configure(text="❌ Ungültige Menge", text_color=COLOR_ERROR)
            return

        side = "BUY" if self._vwap_side.get() == "Kaufen" else "SELL"

        def _do():
            try:
                result = self.xt.calculate_vwap(qty, side)
                inhalt = (f"Durchschnittspreis {zahl(result['vwap'], 6)} USDT · "
                          f"Gesamt {zahl(result['total_cost'], 4)} USDT")
                farbe = COLOR_SUCCESS
                if result["filled"] < qty:
                    inhalt += f" · Orderbuch reicht nur für {zahl(result['filled'], 2)} DOI"
                    farbe = COLOR_WARNING
            except Exception as e:
                inhalt, farbe = f"❌ {e}", COLOR_ERROR
            self._safe_after(0, lambda: self._vwap_result.configure(text=inhalt, text_color=farbe))

        threading.Thread(target=_do, daemon=True).start()

    def _place_order(self):
        """Order bei XT.com aufgeben."""
        if not self.xt or not self.xt.has_credentials:
            self._order_status.configure(text="❌ Kein API-Schlüssel hinterlegt", text_color=COLOR_ERROR)
            return

        side = {"Kaufen": "buy", "Verkaufen": "sell"}[self._order_side.get()]
        order_type = {"Limit": "limit", "Markt": "market"}[self._order_type.get()]

        try:
            quantity = zahl_lesen(self._order_quantity.get())
            if not quantity > 0:
                raise ValueError
        except ValueError:
            self._order_status.configure(text="❌ Bitte eine Menge größer als 0 eingeben", text_color=COLOR_ERROR)
            return

        # Preis ebenfalls im Main-Thread lesen und validieren – Tkinter-Widgets
        # duerfen nicht aus dem Worker-Thread gelesen werden.
        price = None
        if order_type == "limit":
            try:
                price = zahl_lesen(self._order_price.get())
                if not price > 0:
                    raise ValueError
            except ValueError:
                self._order_status.configure(text="❌ Bitte einen Preis größer als 0 eingeben", text_color=COLOR_ERROR)
                return
        elif side == "buy":
            # XT.com verlangt hier einen USDT-Betrag, das Formular kennt nur DOI
            self._order_status.configure(
                text="❌ Kaufen geht nur mit Limit, bitte einen Preis angeben",
                text_color=COLOR_ERROR)
            return

        # Echtes Geld: erst nach Bestaetigung mit dem Wallet-Passwort absenden
        if not self.wm:
            self._order_status.configure(text="❌ Kein Wallet geöffnet", text_color=COLOR_ERROR)
            return
        xt = self.xt
        if order_type == "limit":
            terms = (f"Preis: {zahl_genau(price)} USDT je DOI\n"
                     f"Gesamtwert: {zahl(price * quantity, 4)} USDT")
        else:
            terms = "Preis: aktueller Marktpreis (der Erlös steht vorher nicht fest)"
        pw = PasswordConfirmDialog(
            self,
            title="Order bestätigen",
            message="Nach Eingabe des Wallet-Passworts geht diese Order "
                    f"sofort an XT.com.\n\n{terms}",
            detail=zahl_genau(quantity) + (" DOI KAUFEN" if side == "buy" else " DOI VERKAUFEN"),
        ).get_input()
        if not pw:
            self._order_status.configure(text="Abgebrochen, nichts gesendet", text_color=COLOR_TEXT_DIM)
            return
        self._order_status.configure(text="Passwort wird geprüft …", text_color=COLOR_WARNING)
        self.update_idletasks()
        if not self.wm.verify_password(pw):
            self._order_status.configure(text="❌ Falsches Passwort", text_color=COLOR_ERROR)
            return
        self._order_laeuft = True
        self._order_status.configure(text="Order wird gesendet …", text_color=COLOR_WARNING)
        self._order_btn.configure(state="disabled")
        # Blieb dieselbe Order vorhin ohne Antwort, gilt ihre Kennung weiter. So
        # laesst sie sich wiederfinden und geht nicht zweimal hinaus.
        schluessel = (side, order_type, price, quantity)
        offen = self._order_unklar.get(schluessel)
        kennung = offen or xt.neue_kennung()

        def _do():
            try:
                order = xt.suche_order(kennung) if offen else None
                von_vorhin = order is not None
                if order is None:
                    try:
                        if order_type == "limit":
                            order = xt.place_limit_order(side, price, quantity, client_order_id=kennung)
                        else:
                            order = xt.place_market_order(side, quantity, client_order_id=kennung)
                    except OrderUnklar:
                        self._order_unklar[schluessel] = kennung
                        try:
                            order = xt.suche_order(kennung)
                        except Exception as e:
                            logger.debug("Order %s nicht auffindbar: %s", kennung, e)
                if order is None:
                    inhalt, farbe = (f"⚠ XT.com hat nicht geantwortet. Die Order {kennung} kann trotzdem "
                                     "angekommen sein. Bitte „Offene Orders“ und dein Guthaben bei "
                                     "XT.com prüfen, bevor du es erneut versuchst."), COLOR_WARNING
                else:
                    self._order_unklar.pop(schluessel, None)
                    nummer = f"#{order.get('order_id') or kennung}"
                    stand = str(order.get("status") or "").upper()
                    if stand in ("CANCELED", "REJECTED", "EXPIRED"):
                        teil = order.get("filled") or 0
                        inhalt, farbe = (
                            f"⚠ Die Order {nummer} gilt nicht mehr (Stand bei XT.com: {stand}). Ausgeführt: "
                            f"{zahl(teil)} DOI. Es wurde keine neue gesendet."), COLOR_WARNING
                    elif von_vorhin:
                        inhalt, farbe = (f"{OK} Die Order von vorhin ist angekommen ({nummer}). "
                                         "Es wurde keine neue gesendet."), COLOR_SUCCESS
                    else:
                        inhalt, farbe = f"{OK} Order {nummer} aufgegeben", COLOR_SUCCESS
            except Exception as e:
                inhalt, farbe = f"❌ {self._xt_fehlertext(e)}", COLOR_ERROR

            def _fertig():
                self._order_laeuft = False
                self._order_status.configure(text=inhalt, text_color=farbe)
                self._order_btn.configure(state="disabled" if self._xt_ruht else "normal")
            self._safe_after(0, _fertig)
            self._load_exchange_data()

        threading.Thread(target=_do, daemon=True).start()

    @staticmethod
    def _xt_fehlertext(fehler):
        if "SYMBOL_005" in str(fehler):
            return "API-Trading für DOI/USDT nicht freigeschaltet (SYMBOL_005)"
        return str(fehler)

    def _cancel_all_orders(self):
        """Alle offenen Orders stornieren."""
        if not self.xt or not self.xt.has_credentials:
            return
        if not self._rueckfrage("Alle Orders stornieren?",
                                "Alle offenen DOI/USDT-Orders bei XT.com werden zurückgezogen.",
                                "Alle stornieren"):
            return
        xt = self.xt

        def _do():
            try:
                xt.cancel_all_orders()  # prueft selbst, ob noch eine offen ist
                inhalt, farbe = f"{OK} Alle Orders storniert", COLOR_SUCCESS
            except Exception as e:
                inhalt, farbe = f"❌ {self._xt_fehlertext(e)}", COLOR_ERROR
            self._safe_after(0, lambda: self._order_status.configure(text=inhalt, text_color=farbe))
            self._load_exchange_data()

        threading.Thread(target=_do, daemon=True).start()

    # ──────────────────────────────────────
    # Wallet speichern
    # ──────────────────────────────────────


    # ──────────────────────────────────────
    # Export (v0.9.8)
    # ──────────────────────────────────────

    def _open_export_dialog(self):
        """Oeffnet den Export-Dialog (Transaktionen als CSV/Excel)."""
        loaded = [(i, s["name"]) for i, s in enumerate(self._wallet_slots)
                  if s["loaded"] and s["wm"]]
        if not loaded:
            self._show_error("Es ist kein Wallet geöffnet.")
            return
        if getattr(self, "_export_running", False):
            self._show_error("Ein Export läuft bereits.")
            return
        dlg = ExportDialog(self, loaded, self._active_slot)
        self.wait_window(dlg)
        if dlg.result:
            self._run_export(dlg.result)

    def _run_export(self, opts: dict):
        """
        Fuehrt den Export im Hintergrund aus.

        opts: {"slots": [idx, ...], "symbols": [..], "format": "csv"|"xlsx",
               "full": bool, "path": str}
        CSV : eine Datei je Wallet und Waehrung im gewaehlten Ordner
              (+ eine Gesamtdatei)
        XLSX: eine Arbeitsmappe, ein Blatt je Wallet und Waehrung (+ "Gesamt")
        """
        self._export_running = True
        progress = Dialogfenster(self, "Export", 460)
        progress.abbrechen = lambda: None  # laeuft im Hintergrund weiter
        progress.protocol("WM_DELETE_WINDOW", lambda: None)
        progress.kopf("Transaktionen werden exportiert")
        status_lbl = text(progress, "Einen Moment …", 13, farbe=COLOR_TEXT_DIM, justify="left",
                          wraplength=404)
        status_lbl.pack(fill="x", padx=28, pady=(0, 24))
        progress.fertig(hoehe=150)

        def _status(meldung):
            self._safe_after(0, lambda: status_lbl.configure(text=meldung))

        def _worker():
            written = []
            errors = []
            all_rows = []
            sheets = {}
            namen = set()
            try:
                for slot_idx in opts["slots"]:
                    slot = self._wallet_slots[slot_idx]
                    wm = slot["wm"]
                    if not wm:
                        continue
                    # Gleich benannte Wallets duerfen sich nicht ueberschreiben
                    name = tx_export.eindeutiger_name(slot["name"], namen)
                    _status(f"{name}: Transaktionen werden geladen …")
                    if opts["full"] or not slot.get("hist_data"):
                        data = self._fetch_history_data(
                            wm, full=opts["full"],
                            status_cb=lambda txt, n=name: _status(f"{n}: {txt}"))
                        slot["hist_data"] = data
                    else:
                        data = slot["hist_data"]
                    if data.get("_incomplete"):
                        errors.append(f"{name}: unvollständig ({', '.join(data['_incomplete'])})")

                    normalized = []
                    for chain, txs in data.items():
                        if chain.startswith("_") or not isinstance(txs, list):
                            continue
                        for tx in txs:
                            n = self._normalize_tx(tx, chain, wm=wm)
                            if n:
                                normalized.append(n)

                    for symbol in opts["symbols"]:
                        rows = tx_export.build_rows(name, symbol, normalized, self._tx_notes)
                        all_rows.extend(rows)
                        if not rows and not opts.get("empty_files", False):
                            continue
                        if opts["format"] == "csv":
                            fname = tx_export.export_filename(name, symbol, "csv")
                            written.append(tx_export.write_csv(Path(opts["path"]) / fname, rows))
                        else:
                            sheets[f"{name} – {symbol}"] = rows

                if opts["format"] == "csv":
                    if len(opts["slots"]) > 1 or len(opts["symbols"]) > 1:
                        fname = tx_export.export_filename("Alle-Wallets", "Gesamt", "csv")
                        written.append(tx_export.write_csv(Path(opts["path"]) / fname, all_rows))
                else:
                    if len(sheets) != 1:
                        sheets = {"Gesamt": all_rows, **sheets}
                    written.append(tx_export.write_xlsx(opts["path"], sheets))
            except Exception as e:
                logger.error("Export fehlgeschlagen: %s", e, exc_info=True)
                errors.append(f"Fehler: {e}")

            def _done():
                self._export_running = False
                try:
                    progress.destroy()
                except Exception:
                    pass
                lines = []
                if written:
                    lines.append(f"{len(written)} Datei(en) geschrieben, "
                                 f"{len(all_rows)} Transaktion(en):")
                    for w in written[:8]:
                        lines.append("• " + os.path.basename(w))
                    if len(written) > 8:
                        lines.append(f"• ... und {len(written) - 8} weitere")
                    lines.append("")
                    lines.append("Ordner: " + os.path.dirname(written[0]))
                else:
                    lines.append("Keine Datei geschrieben.")
                if errors:
                    lines.append("")
                    lines.append("Hinweise:")
                    lines.extend("• " + e for e in errors)
                self._show_info_popup("Export abgeschlossen" if written else "Export fehlgeschlagen",
                                      "\n".join(lines))

            self._safe_after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _show_info_popup(self, title: str, msg: str):
        """Einfaches Hinweisfenster (mehrzeilig, markierbarer Text)."""
        dialog = Dialogfenster(self, title, 560)
        dialog.kopf(title)
        box = textfeld(dialog, 220)
        box.configure(wrap="word", font=schrift(13))
        box.pack(fill="both", expand=True, padx=28)
        textfeld_setzen(box, msg)
        dialog.knopfzeile(("Schließen", dialog.destroy, "haupt"))
        dialog.fertig()

    def _show_info_dialog(self):
        """
        Info-Dialog: App-Version, geladene Wallet-Slots, Pfade.

        Bewusst kompakt und kein Diagnose-Doppelgänger – für die ausführliche
        technische Diagnose existiert _show_debug_info().
        """
        import platform as _platform
        import sys as _sys

        dialog = Dialogfenster(self, f"Info – {APP_NAME}", 660)
        dialog.kopf(f"{APP_NAME} {APP_VERSION}", f"{COPYRIGHT} · {LICENSE_INFO}")
        box = textfeld(dialog, 340)
        box.pack(fill="both", expand=True, padx=28)

        lines: list[str] = []
        lines.append("─── System ──────────────────────────────────────")
        lines.append(f"Python    : {_sys.version.split()[0]}")
        lines.append(f"Plattform : {_platform.platform()}")
        lines.append(f"Projekt   : {PROJECT_ROOT}")
        lines.append("")

        lines.append("─── Geöffnete Wallets ───────────────────────────")
        any_loaded = False
        for i, slot in enumerate(self._wallet_slots):
            if not slot.get("loaded") and not slot.get("dat_file"):
                continue
            any_loaded = True
            marker = "●" if slot.get("loaded") else "○"
            name = slot.get("name", f"Wallet-{i+1}")
            dat = slot.get("dat_file") or "(kein Pfad gespeichert)"
            lines.append(f"{marker} Slot {i+1}: {name}")
            lines.append(f"    Datei : {dat}")

            if dat and dat != "(kein Pfad gespeichert)":
                state_path = str(dat) + ".state.json"
                exists = os.path.exists(state_path)
                lines.append(f"    State : {state_path}  [{'gefunden' if exists else 'noch nicht angelegt'}]")

            wm = slot.get("wm")
            if wm and wm.doi:
                try:
                    info = wm.doi.info()
                    lines.append(
                        f"    Netz  : {info.get('network','?')}  "
                        f"|  Adressen: {info.get('total_addresses','?')}  "
                        f"(receive={info.get('receive_addresses','?')}, "
                        f"change={info.get('change_addresses','?')})"
                    )
                    last_disc = info.get("last_discover")
                    if last_disc:
                        lines.append(f"    Discovery: {last_disc}")
                except Exception as e:
                    lines.append(f"    (Wallet-Info-Fehler: {e})")

                # DOI-Saldo, falls verbunden – cache-basiert, keine neue Abfrage
                bal_cache = getattr(wm.doi, "_balance_cache", {}) or {}
                if bal_cache:
                    try:
                        total_sat = sum(b.get("confirmed", 0) + b.get("unconfirmed", 0)
                                        for b in bal_cache.values())
                        from src.wallet.crypto_utils import satoshi_to_doi
                        lines.append(f"    Saldo : {satoshi_to_doi(total_sat):.8f} DOI")
                    except Exception:
                        pass
            lines.append("")

        if not any_loaded:
            lines.append("  (Keine Wallets geladen)")
            lines.append("")

        # v0.9.8: Ressourcen-Check (Diagnose fuer "Language not detected" u.ae.)
        lines.append("─── Ressourcen ──────────────────────────────────")
        lines.append(f"BIP-39-Wortliste : eingebettet [{'OK' if _verify_wordlist() else 'FEHLER'}]")
        _ca = _ca_bundle_path()
        if _ca:
            lines.append(f"CA-Bundle        : {_ca}  [{'gefunden' if os.path.exists(_ca) else 'FEHLT'}]")
        if getattr(sys, "frozen", False):
            _mei = getattr(sys, "_MEIPASS", "")
            lines.append(f"Temp-Verzeichnis : {_mei}  [{'vorhanden' if _mei and os.path.isdir(_mei) else 'FEHLT'}]")
        lines.append("")

        lines.append("─── Quellen ─────────────────────────────────────")
        lines.append(f"GitHub: {GITHUB_URL}")

        textfeld_setzen(box, "\n".join(lines))
        dialog.knopfzeile(("Schließen", dialog.destroy, "haupt"))
        dialog.fertig()

    def _show_debug_info(self):
        """
        Zeigt Diagnose-Informationen zum aktuellen Wallet.

        Die Datensammlung macht dutzende Netzwerk-Calls und laeuft deshalb in
        einem Worker-Thread; der Dialog zeigt solange "⏳ Sammle Diagnose...".
        """
        dialog = Dialogfenster(self, "Wallet-Diagnose", 660)
        dialog.kopf("Wallet-Diagnose", "Technische Einzelheiten zum geöffneten Wallet. Fehlt "
                                       "Guthaben, durchsucht die Tiefensuche 300 weitere Adressen.")
        box = textfeld(dialog, 340)
        box.pack(fill="both", expand=True, padx=28)
        textfeld_setzen(box, "Diagnose läuft …")
        deep_btn, _ = dialog.knopfzeile(("Tiefensuche starten", None, "neben"),
                                        ("Schließen", dialog.destroy, "haupt"))
        dialog.fertig()

        # Kontext fuer den Worker einfrieren
        wm = self.wm
        slot = self._wallet_slots[self._active_slot]
        active_slot = self._active_slot
        block_heights = dict(self._block_heights)
        slot_idx = active_slot

        def _deep_scan():
            """v0.9.9: Tiefensuche im Worker, danach Salden und Liste neu laden."""
            if not wm or not wm.doi or not wm.doi.electrum:
                self._show_error("Tiefensuche: DOI-Wallet nicht verbunden.")
                return
            deep_btn.configure(state="disabled", text="Läuft, 1 bis 2 Minuten …")

            def _run():
                try:
                    diag = wm.deep_scan(gap_limit=300)
                    msg = (f"Tiefensuche fertig: Empfang bis Index {diag['receive'].get('max_used_index')}, "
                           f"Wechselgeld bis Index {diag['change'].get('max_used_index')}, "
                           f"{diag.get('known_addresses_total')} Adressen bekannt.")
                    self._load_balances(wm, slot["balances"], slot.setdefault("bal_status", {}))
                except Exception as e:
                    msg = f"Tiefensuche fehlgeschlagen: {e}"

                def _done():
                    try:
                        deep_btn.configure(state="normal", text="Tiefensuche starten")
                        box.configure(state="normal")
                        box.insert("end", "\n\n" + msg)
                        box.see("end")
                        box.configure(state="disabled")
                    except Exception:
                        pass
                    if slot_idx == self._active_slot:
                        self._balances = slot["balances"].copy()
                        self._bal_status = dict(slot.get("bal_status", {}))
                        self._refresh_dashboard()
                        self._refresh_history_async(force=True)

                self._safe_after(0, _done)

            threading.Thread(target=_run, daemon=True).start()

        deep_btn.configure(command=_deep_scan)

        def _gather():
            lines = self._collect_debug_lines(wm, slot, active_slot, block_heights)

            def _fill():
                try:
                    textfeld_setzen(box, "\n".join(lines))
                except Exception:
                    pass  # Dialog wurde inzwischen geschlossen

            self._safe_after(0, _fill)

        threading.Thread(target=_gather, daemon=True).start()

    def _collect_debug_lines(self, wm, slot, active_slot, block_heights):
        """Sammelt die Diagnose-Zeilen (laeuft im Worker-Thread, netzwerk-lastig)."""
        lines = []
        lines.append(f"=== DOI-Wallet-iX v{APP_VERSION} - Diagnose ===")
        lines.append(f"Aktiver Tab: {slot['name']} (Slot {active_slot})")
        lines.append(f"Wallet-Datei: {slot.get('dat_file', '?')}")
        lines.append(f"Block-Hoehen: DOI={block_heights.get('doi', '?')} ETH={block_heights.get('eth', '?')}")
        lines.append("")

        if wm:
            # DOI
            lines.append("── DOI ──")
            if wm.doi:
                doi = wm.doi
                addrs = getattr(doi, '_known_addresses', {})
                lines.append(f"Seed initialisiert: {doi.seed_manager.is_initialized if doi.seed_manager else '?'}")
                lines.append(f"ElectrumX verbunden: {doi.electrum is not None}")
                lines.append(f"Known Addresses: {len(addrs)}")

                receive_addrs = [a for a, i in addrs.items() if i.get('change') == 0]
                change_addrs = [a for a, i in addrs.items() if i.get('change') == 1]
                lines.append(f"  Empfangs-Adressen: {len(receive_addrs)}")
                lines.append(f"  Wechselgeld-Adressen: {len(change_addrs)}")
                # v0.9.9: Indizes (naechster freier / letzter benutzter)
                mu = getattr(doi, "_max_used", {}) or {}
                lines.append(f"  Naechster Index: Empfang {getattr(doi, '_receive_index', '?')}, "
                             f"Wechselgeld {getattr(doi, '_change_index', '?')}")
                lines.append(f"  Letzter benutzter Index: Empfang {mu.get(0)}, Wechselgeld {mu.get(1)}")
                lines.append(f"  Beobachtete Adressen: {len(getattr(doi, '_watch', []) or [])}")

                # Primary Address
                try:
                    primary = doi.seed_manager.get_receive_address(0)
                    lines.append(f"Primaer-Adresse: {primary}")
                    lines.append(f"  In known_addresses: {'Ja' if primary in addrs else 'NEIN!'}")
                except Exception as e:
                    lines.append(f"Primaer-Adresse: Fehler ({e})")

                # Balance direkt abfragen
                if doi.electrum:
                    try:
                        bal = doi.get_balance(force_refresh=True)
                        lines.append(f"Balance (confirmed): {bal.get('confirmed_doi', 0)} DOI")
                        lines.append(f"Balance (unconfirmed): {bal.get('unconfirmed_doi', 0)} DOI")
                        lines.append(f"Balance (total): {bal.get('total_doi', 0)} DOI")
                    except Exception as e:
                        lines.append(f"Balance: Fehler ({e})")

                    # Einzelne Adressen mit Balance
                    lines.append("")
                    lines.append("Adressen mit Guthaben:")
                    found_any = False
                    for addr in (doi._active_addresses() if hasattr(doi, "_active_addresses") else list(addrs.keys())[:30]):
                        try:
                            ab = doi.electrum.get_balance(addr)
                            total = ab.get('confirmed', 0) + ab.get('unconfirmed', 0)
                            if total > 0:
                                found_any = True
                                idx = addrs[addr].get('index', '?')
                                chg = 'change' if addrs[addr].get('change') else 'receive'
                                lines.append(f"  {addr} ({chg} #{idx}): {total/1e8:.8f} DOI")
                        except Exception:
                            pass
                    if not found_any:
                        lines.append("  (keine)")
                else:
                    lines.append("ElectrumX: NICHT VERBUNDEN")
            else:
                lines.append("DOI-Wallet: nicht initialisiert")

            lines.append("")

            # Tron
            lines.append("── Tron ──")
            if wm.tron:
                lines.append(f"Adresse: {wm.tron.primary_address}")
                try:
                    lines.append(f"TRX: {wm.tron.get_trx_balance()}")
                    lines.append(f"USDT: {wm.tron.get_usdt_balance()}")
                except Exception as e:
                    lines.append(f"Balance: Fehler ({e})")
            else:
                lines.append("Tron: nicht initialisiert")

            lines.append("")

            # ETH
            lines.append("── Ethereum ──")
            if wm.eth:
                lines.append(f"Adresse: {wm.eth.address}")
                lines.append(f"Verbunden: {wm.eth.is_connected}")
                try:
                    lines.append(f"ETH: {wm.eth.get_eth_balance()}")
                    lines.append(f"wDOI: {wm.eth.get_wdoi_balance()}")
                except Exception as e:
                    lines.append(f"Balance: Fehler ({e})")
            else:
                lines.append("ETH: nicht initialisiert")
        else:
            lines.append("Kein WalletManager geladen!")

        return lines

    def _show_seed_phrase(self):
        """Zeigt die Seed-Phrase nach Passwort-Bestätigung an."""
        if not self.wm:
            return

        # Prüfe ob Mnemonic verfügbar
        mnemonic = getattr(self.wm, '_mnemonic', None)
        if not mnemonic:
            self._show_error("Seed-Wörter nicht verfügbar. Bitte das Wallet neu öffnen.")
            return

        wm = self.wm
        dialog = Hintergrunddialog(self, "Seed-Wörter anzeigen", 440)
        dialog.kopf("Seed-Wörter anzeigen", "Bitte bestätige mit deinem Wallet-Passwort. Achte darauf, "
                                            "dass niemand auf den Bildschirm schaut.")
        pw_entry = feld(dialog, "Passwort", show="●")
        pw_entry.pack(fill="x", padx=28, pady=(4, 0))
        error_label = text(dialog, "", 13, farbe=COLOR_ERROR)
        error_label.pack(fill="x", padx=28)

        def _pruefen(password):
            # Passwort kryptographisch verifizieren (scrypt), kein Vergleich im Klartext
            if not wm.verify_password(password):
                raise ValueError("Falsches Passwort")

        def _zeigen(_):
            dialog.destroy()
            SeedDialog(self, mnemonic)

        def confirm(event=None):
            password = pw_entry.get()
            if not password:
                error_label.configure(text="Bitte das Passwort eingeben.")
                return
            dialog.ausfuehren(lambda: _pruefen(password), anzeigen, "Einen Moment …",
                              error_label, _zeigen)

        pw_entry.bind("<Return>", confirm)
        _, anzeigen = dialog.knopfzeile(("Abbrechen", dialog.destroy, "neben"),
                                        ("Anzeigen", confirm, "haupt"))
        dialog.fertig(pw_entry)


    def _save_safety_ui(self):
        """Speichert Sicherheitseinstellungen aus der UI."""
        limit_str = self._limit_entry.get().strip()
        try:
            limit = zahl_lesen(limit_str) if limit_str else 0
        except ValueError:
            # Ein Tippfehler darf das Limit nicht unbemerkt abschalten
            self._safety_status.configure(text="Tageslimit ist keine Zahl, nichts gespeichert",
                                          text_color=COLOR_ERROR)
            return
        self._daily_limit_eur = limit
        self._undo_seconds = int(self._undo_var.get() or 0)
        if self._save_safety_settings():
            self._safety_status.configure(text=f"{OK} Gespeichert", text_color=COLOR_SUCCESS)
        else:
            self._safety_status.configure(text="Speichern fehlgeschlagen", text_color=COLOR_ERROR)

    def _estimate_eur_value(self, amount, chain):
        """
        Rechnet einen Betrag grob in EUR um (vereinfacht: USDT ≈ EUR).
        None, wenn der DOI-Kurs nicht geladen ist (nicht 0: das Tageslimit
        waere sonst wirkungslos).
        """
        if chain in ("DOI", "wDOI") and not self._price_doi > 0:
            return None
        if chain == "DOI":
            return amount * self._price_doi  # DOI → USDT ≈ EUR
        elif chain == "USDT":
            return amount
        elif chain == "TRX":
            return amount * 0.28  # Grobe Schaetzung
        elif chain in ("ETH", "wDOI"):
            return amount * self._price_doi if chain == "wDOI" else amount * 2500
        return amount

    def _check_daily_limit(self, amount, chain):
        """
        Prueft ob das Tageslimit ueberschritten wird. Gibt True zurueck wenn OK.

        Reine Pruefung – verbucht wird der Betrag erst nach erfolgreichem
        wm.send() im Send-Thread (_add_daily_send). Abbrueche und Fehler
        verbrauchen das Limit damit nicht mehr.
        """
        if self._daily_limit_eur <= 0:
            return True  # Kein Limit

        eur_value = self._estimate_eur_value(amount, chain)
        today_total = self._get_today_sent_eur()
        stand = (f"Tageslimit: {zahl(self._daily_limit_eur, 2)} EUR\n"
                 f"Heute gesendet: {zahl(today_total, 2)} EUR\n")
        if eur_value is None:
            heading = "Tageslimit nicht prüfbar"
            details = ("Der DOI-Kurs ist nicht geladen, der Wert in EUR ist unbekannt.\n" + stand
                       + f"Diese Sendung: {zahl_genau(amount)} {chain}, wird nicht angerechnet")
        elif today_total + eur_value > self._daily_limit_eur:
            heading = "Tageslimit überschritten"
            details = (stand + f"Diese Sendung: etwa {zahl(eur_value, 2)} EUR\n"
                       f"Danach: etwa {zahl(today_total + eur_value, 2)} EUR")
            if chain in ("DOI", "wDOI") and self._preis_alt:
                details += f"\nGerechnet mit dem DOI-Kurs vom {self._tag(self._preis_alt)}."
        else:
            return True
        # Kein _add_daily_send hier – Verbuchung erst nach Sende-Erfolg
        return self._rueckfrage(heading, details, "Trotzdem senden")

    def _show_undo_countdown(self, chain, addr, amount):
        """Zeigt Countdown-Dialog. Gibt True zurueck wenn TX ausgefuehrt werden soll."""
        if self._undo_seconds <= 0:
            return True

        dialog = Dialogfenster(self, "Bedenkzeit", 500)
        dialog._finished = False
        dialog.kopf("Wird gleich gesendet")
        countdown_label = ctk.CTkLabel(dialog, text=str(self._undo_seconds), font=schrift(54, True),
                                       text_color=COLOR_ACCENT_TEXT)
        countdown_label.pack(pady=(0, 4))
        ctk.CTkLabel(dialog, text=f"{zahl_genau(amount)} {chain} an", font=schrift(15, True),
                     text_color=COLOR_TEXT).pack()
        ctk.CTkLabel(dialog, text=group_addr(addr), font=(MONO, 14), text_color=COLOR_TEXT,
                     wraplength=430).pack(padx=28, pady=(4, 6))
        knopf(dialog, "Abbrechen, nicht senden", dialog.destroy, "gefahr", hoehe=50,
              font=schrift(16, True)).pack(fill="x", padx=28, pady=(10, 24))
        dialog.fertig()

        # Countdown: nur der Ablauf sendet, jedes Schliessen bricht ab
        remaining = [self._undo_seconds]

        def tick():
            if not dialog.winfo_exists():
                return
            remaining[0] -= 1
            if remaining[0] <= 0:
                dialog._finished = True
                dialog.destroy()
                return
            countdown_label.configure(
                text=str(remaining[0]),
                text_color=COLOR_WARNING if remaining[0] <= 5 else COLOR_ACCENT_TEXT)
            dialog.after(1000, tick)

        dialog.after(1000, tick)
        self.wait_window(dialog)
        return dialog._finished

    def _save_wallet(self):
        if not self.wm:
            return
        try:
            slot = self._wallet_slots[self._active_slot]
            path = slot.get("dat_file") or self.wm.wallet_path or f"wallet-{self._active_slot+1}.dat"
            self.wm.save(path)
            slot["dat_file"] = path
            self._wallet_info_label.configure(
                text=f"{OK} Gespeichert: {path}",
                text_color=COLOR_SUCCESS,
            )
        except Exception as e:
            self._wallet_info_label.configure(
                text=f"❌ Fehler: {e}",
                text_color=COLOR_ERROR,
            )

    # ──────────────────────────────────────
    # Fehleranzeige
    # ──────────────────────────────────────

    def _on_close(self):
        """Wallet sauber beenden."""
        # Laufende Sendung? Erst nachfragen – sonst geht die Status-Anzeige
        # der Transaktion verloren.
        if self._send_in_progress or self._order_laeuft:
            from tkinter import messagebox
            if not messagebox.askyesno(
                "Transaktion läuft",
                "Eine Transaktion oder Order wird gerade gesendet.\n"
                "Wirklich beenden?",
                parent=self,
            ):
                return

        # Ab jetzt keine Worker-Callbacks mehr annehmen (_safe_after no-op)
        self._closing = True

        # Geplanten History-Auto-Refresh stornieren
        if self._history_autorefresh_id is not None:
            try:
                self.after_cancel(self._history_autorefresh_id)
            except Exception:
                pass
            self._history_autorefresh_id = None

        # Anstehenden Tab-Klick stornieren
        self._cancel_pending_tab_click()

        try:
            self._save_tab_config()
        except Exception:
            pass
        self.destroy()

    def _show_error(self, msg):
        dialog = Dialogfenster(self, "Fehler", 440)
        dialog.kopf("Das hat nicht geklappt", farbe=COLOR_ERROR)
        text(dialog, msg, 13, justify="left", wraplength=384).pack(fill="x", padx=28)
        dialog.knopfzeile(("Schließen", dialog.destroy, "haupt"))
        dialog.fertig()


# ──────────────────────────────────────────────
# Export-Dialog (v0.9.8)
# ──────────────────────────────────────────────

class ExportDialog(Dialogfenster):
    """
    Auswahl fuer den Transaktions-Export: Wallets, Waehrungen, Format,
    Umfang. Ergebnis in self.result (dict) oder None bei Abbruch.
    """

    def __init__(self, parent, loaded_slots, active_slot):
        super().__init__(parent, "Transaktionen exportieren", 540)
        self.result = None
        self.kopf("Transaktionen exportieren",
                  "Je Wallet und Währung entsteht eine CSV-Datei oder ein Excel-Blatt.")

        def _haken(eltern, beschriftung, var, **kw):
            return ctk.CTkCheckBox(eltern, text=beschriftung, variable=var, font=schrift(13),
                                   text_color=COLOR_TEXT, checkbox_width=20, checkbox_height=20,
                                   border_width=2, border_color=COLOR_TEXT_DIM,
                                   fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, **kw)

        def _abschnitt(titel):
            text(self, titel, 13, True).pack(fill="x", padx=28, pady=(8, 2))
            f = ctk.CTkFrame(self, fg_color="transparent")
            f.pack(fill="x", padx=28)
            return f

        f = _abschnitt("Wallets")
        self._wallet_vars = {}
        for n, (idx, name) in enumerate(loaded_slots):
            var = ctk.BooleanVar(value=(idx == active_slot))
            self._wallet_vars[idx] = var
            _haken(f, name, var).grid(row=n // 3, column=n % 3, sticky="w", padx=(0, 18), pady=3)
        if len(loaded_slots) > 1:
            knopf(f, "Alle auswählen", lambda: self._set_all(self._wallet_vars, True), "still",
                  hoehe=28, width=110).grid(row=9, column=0, sticky="w", pady=(2, 0))

        f = _abschnitt("Währungen")
        self._symbol_vars = {}
        for sym in tx_export.SYMBOLS:
            var = ctk.BooleanVar(value=True)
            self._symbol_vars[sym] = var
            _haken(f, sym, var, width=84).pack(side="left", padx=(0, 8), pady=3)

        f = _abschnitt("Format")
        formats = (["Excel (.xlsx)"] if tx_export.HAS_OPENPYXL else []) + ["CSV"]
        self._format = umschalter(f, formats)
        self._format.pack(fill="x", pady=3)

        f = _abschnitt("Umfang")
        self._full_var = ctk.BooleanVar(value=True)
        _haken(f, "Alle Transaktionen neu laden (vollständig, dauert länger)",
               self._full_var).pack(anchor="w", pady=3)
        text(f, "Ohne Haken wird die angezeigte Liste exportiert, höchstens 200 je Währung.",
             12, farbe=COLOR_TEXT_DIM).pack(fill="x")

        self._err = text(self, "", 13, farbe=COLOR_ERROR)
        self._err.pack(fill="x", padx=28, pady=(6, 0))
        self.knopfzeile(("Abbrechen", self.abbrechen, "neben"),
                        ("Exportieren", self._confirm, "haupt"))
        self.fertig()

    @staticmethod
    def _set_all(vars_dict, value):
        for v in vars_dict.values():
            v.set(value)

    def abbrechen(self):
        self.result = None
        self.destroy()

    def _confirm(self):
        from tkinter import filedialog
        slots = [i for i, v in self._wallet_vars.items() if v.get()]
        symbols = [s for s, v in self._symbol_vars.items() if v.get()]
        if not slots:
            self._err.configure(text="Bitte mindestens ein Wallet auswählen.")
            return
        if not symbols:
            self._err.configure(text="Bitte mindestens eine Währung auswählen.")
            return
        fmt = "xlsx" if self._format.get().startswith("Excel") else "csv"
        if fmt == "csv":
            path = filedialog.askdirectory(parent=self, title="Zielordner für CSV-Dateien")
        else:
            from datetime import datetime as _dt
            path = filedialog.asksaveasfilename(
                parent=self, title="Excel-Datei speichern",
                defaultextension=".xlsx",
                initialfile=f"Transaktionen_{_dt.now().strftime('%Y-%m-%d')}.xlsx",
                filetypes=[("Excel-Arbeitsmappe", "*.xlsx")])
        if not path:
            return
        self.result = {
            "slots": slots,
            "symbols": symbols,
            "format": fmt,
            "full": bool(self._full_var.get()),
            "path": path,
        }
        self.destroy()


# ──────────────────────────────────────────────
# Hauptprogramm
# ──────────────────────────────────────────────

def main():
    setup_logging()
    ensure_persistent_ca_bundle()
    _kern_im_hintergrund()  # nach dem CA-Bundle, das requests beim Laden liest
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")

    app = WalletApp()
    app.mainloop()


if __name__ == "__main__":
    main()
