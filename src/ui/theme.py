"""
Farben, Schriften, Symbole und Zahlenformat der Oberflaeche.

Alles, was das Aussehen bestimmt, steht hier an einer Stelle. Symbole kommen
aus der Windows-Schrift "Segoe MDL2 Assets" und werden nur einmal gezeichnet.
Fehlt die Schrift, liefert symbol() None, die Beschriftung bleibt bedienbar.

© 2026 Ottmar Neuburger, WEBanizer AG – MIT License
"""

import math
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont, ImageTk

# ── Farben ──
COLOR_BG = "#10151d"
COLOR_SIDEBAR = "#0b0f16"
COLOR_CARD = "#19212c"
COLOR_HOVER = "#232e3c"
COLOR_FIELD = "#0f141b"
COLOR_LINE = "#2a3645"
COLOR_ACCENT = "#0f7f78"        # Flaechen mit weisser Schrift
COLOR_ACCENT_HOVER = "#12958d"
COLOR_ACCENT_TEXT = "#2dd4bf"   # Schrift und Symbole auf dunklem Grund
COLOR_SUCCESS = "#34d399"
COLOR_WARNING = "#fbbf24"
COLOR_ERROR = "#fb7185"
COLOR_DANGER = "#b4233c"        # Flaechen fuer Warnaktionen
COLOR_DANGER_HOVER = "#cf2f4b"
COLOR_TEXT = "#edf2f7"
COLOR_TEXT_DIM = "#9aa8b9"

WAEHRUNGEN = {
    # Symbol: (Name, Netzwerk, Farbe, Zeichen, Nachkommastellen)
    "DOI": ("Doichain", "Doichain", "#f7931a", "D", 8),
    "TRX": ("Tron", "Tron", "#ef4444", "T", 6),
    "USDT": ("Tether", "Tron, TRC-20", "#26a17b", "$", 2),
    "ETH": ("Ether", "Ethereum", "#7b8ff0", "E", 6),
    "wDOI": ("Wrapped DOI", "Ethereum, ERC-20", "#c9731a", "w", 4),
}

RADIUS_BUTTON = 8
RADIUS_CARD = 12

MONO = "Consolas"


def schrift(groesse: int, fett: bool = False) -> tuple:
    """Schrift als Tupel. Spart gegenueber CTkFont ein Tk-Objekt je Element."""
    return ("Segoe UI Semibold" if fett else "Segoe UI", groesse)


# ── Zahlen ──

def zahl(wert: float, stellen: int = 8, mindestens: int = 2) -> str:
    """
    Betrag zum Anzeigen: Dezimalkomma, schmales Leerzeichen als Tausendertrenner
    (ein Punkt waere mit dem Dezimalpunkt zu verwechseln), ohne Nullen am Ende.
    """
    ganz, _, rest = f"{wert:,.{stellen}f}".partition(".")
    rest = rest.rstrip("0").ljust(min(mindestens, stellen), "0")
    return ganz.replace(",", "\u202f") + ("," + rest if rest else "")


def zahl_genau(wert: float) -> str:
    """Betrag mit allen eingegebenen Stellen, fuer alles, was bestaetigt wird."""
    stellen = len(format(Decimal(repr(wert)), "f").partition(".")[2])
    return zahl(wert, max(2, stellen), 0)


def zahl_lesen(text: str) -> float:
    """
    Eingabe in eine Zahl umwandeln, Komma und Punkt gelten als Dezimalzeichen.

    Zwei Trennzeichen (1.000,50) sind mehrdeutig und werden abgelehnt, ebenso
    Vorzeichen, "nan", "inf" und Exponenten. Raises: ValueError.
    """
    roh = re.sub(r"[\s\u00a0\u202f]", "", text)
    if not re.fullmatch(r"[0-9]+([.,][0-9]*)?|[.,][0-9]+", roh):
        raise ValueError(f"Keine gueltige Zahl: {text!r}")
    ergebnis = float(roh.replace(",", "."))
    if not math.isfinite(ergebnis):
        raise ValueError(f"Keine gueltige Zahl: {text!r}")
    return ergebnis


# ── Symbole ──

GLYPHEN = {
    "start": 0xE80F, "senden": 0xE724, "empfangen": 0xE896, "liste": 0xE81C,
    "boerse": 0xE9D2, "einstellungen": 0xE713, "info": 0xE946, "aus": 0xE7E8,
    "kopieren": 0xE8C8, "laden": 0xE72C, "neu": 0xE710, "stift": 0xE70F,
    "haken": 0xE73E, "warnung": 0xE7BA, "schloss": 0xE72E, "offen": 0xE785,
    "schild": 0xEA18, "schluessel": 0xE8D7, "speichern": 0xE74E,
    "einfuegen": 0xE77F, "auf": 0xE74A, "ab": 0xE74B, "zurueck": 0xE72B,
    "suche": 0xE721, "auge": 0xE890, "wieder": 0xE777, "ordner": 0xE8B7,
    "links": 0xE76B, "rechts": 0xE76C, "tausch": 0xE8AB,
}

_speicher: dict = {}


def zuruecksetzen():
    """Verwirft alle Bilder (sie gehoeren immer zu genau einem Hauptfenster)."""
    _speicher.clear()


def _schriftdatei(name: str):
    pfad = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
    return str(pfad) if pfad.exists() else None


def _glyphe(name: str, px: int, farbe: str):
    datei = _schriftdatei("segmdl2.ttf")
    if not datei:
        return None
    bild = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    ImageDraw.Draw(bild).text((px / 2, px / 2), chr(GLYPHEN[name]), fill=farbe,
                              font=ImageFont.truetype(datei, px), anchor="mm")
    return bild


def _kreis(px: int, grund: str):
    gross = Image.new("RGBA", (px * 4, px * 4), (0, 0, 0, 0))
    ImageDraw.Draw(gross).ellipse((0, 0, px * 4 - 1, px * 4 - 1), fill=grund)
    return gross.resize((px, px), Image.LANCZOS)




def _bild(schluessel, erzeugen, groesse: int):
    if schluessel not in _speicher:
        # Doppelt gerechnet, damit es auch auf Bildschirmen mit 200 % scharf ist
        roh = erzeugen(groesse * 2)
        _speicher[schluessel] = roh and ctk.CTkImage(roh, size=(groesse, groesse))
    return _speicher[schluessel]


def symbol(name: str, groesse: int = 16, farbe: str = COLOR_TEXT):
    """Symbol als CTkImage oder None, wenn die Symbolschrift fehlt."""
    return _bild((name, groesse, farbe), lambda px: _glyphe(name, px, farbe), groesse)


def _muenze(px: int, kuerzel: str):
    _, _, farbe, zeichen, _ = WAEHRUNGEN[kuerzel]
    bild = _kreis(px, farbe)
    datei = _schriftdatei("segoeuib.ttf")
    if datei:
        ImageDraw.Draw(bild).text((px / 2, px / 2), zeichen, fill="white",
                                  font=ImageFont.truetype(datei, int(px * .52)), anchor="mm")
    return bild


def muenze(kuerzel: str, groesse: int = 32):
    """Rundes Zeichen einer Waehrung als CTkImage."""
    return _bild(("muenze", kuerzel, groesse), lambda px: _muenze(px, kuerzel), groesse)


def richtungsbild(richtung: str, px: int):
    """Pfeil im Kreis fuer die Umsatzliste, als Bild fuer tk.Canvas."""
    schluessel = ("richtung", richtung, px)
    if schluessel not in _speicher:
        name, farbe, grund = {
            "received": ("ab", COLOR_SUCCESS, "#17382f"),
            "sent": ("auf", COLOR_TEXT, "#2b3747"),
        }.get(richtung, ("tausch", COLOR_TEXT_DIM, "#2b3747"))
        bild = _kreis(px, grund)
        pfeil = _glyphe(name, int(px * .5), farbe)
        if pfeil:
            rand = (px - pfeil.width) // 2
            bild.alpha_composite(pfeil, (rand, rand))
        _speicher[schluessel] = ImageTk.PhotoImage(bild)
    return _speicher[schluessel]


def _assets() -> Path:
    basis = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return basis / "assets"


def logo(groesse: int = 40):
    datei = _assets() / "doi-wallet.png"
    if not datei.exists():
        return None
    if ("logo", groesse) not in _speicher:
        with Image.open(datei) as bild:
            _speicher[("logo", groesse)] = ctk.CTkImage(bild.convert("RGBA"),
                                                        size=(groesse, groesse))
    return _speicher[("logo", groesse)]


def fenstersymbol(fenster):
    """Eigenes Symbol in Titelleiste und Taskleiste."""
    datei = _assets() / "doi-wallet.ico"
    if sys.platform.startswith("win") and datei.exists():
        try:
            fenster.iconbitmap(str(datei))
        except Exception:
            pass
