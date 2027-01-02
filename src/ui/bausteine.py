"""
Bausteine der Oberflaeche: Knoepfe, Karten, Dialogfenster, Umsatzliste.

© 2026 Ottmar Neuburger, WEBanizer AG – MIT License
"""

import ctypes
import tkinter as tk
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from ctypes import wintypes
from tkinter import font as tkfont

import customtkinter as ctk

from .theme import (
    COLOR_ACCENT, COLOR_ACCENT_HOVER, COLOR_BG, COLOR_CARD, COLOR_DANGER,
    COLOR_DANGER_HOVER, COLOR_FIELD, COLOR_HOVER, COLOR_LINE,
    COLOR_SUCCESS, COLOR_TEXT, COLOR_TEXT_DIM, COLOR_WARNING, MONO,
    RADIUS_BUTTON, RADIUS_CARD, fenstersymbol, richtungsbild, schrift, symbol,
)

_ARTEN = {
    # Art: (Flaeche, Hover, Rand, Schriftfarbe)
    "haupt": (COLOR_ACCENT, COLOR_ACCENT_HOVER, None, "white"),
    "neben": (COLOR_CARD, COLOR_HOVER, COLOR_LINE, COLOR_TEXT),
    "still": ("transparent", COLOR_HOVER, None, COLOR_TEXT_DIM),
    "gefahr": (COLOR_DANGER, COLOR_DANGER_HOVER, None, "white"),
}


def knopf(parent, text="", command=None, art="neben", bild=None, hoehe=36, **kw):
    """Knopf in einer der vier Arten: haupt, neben, still, gefahr."""
    flaeche, hover, rand, farbe = _ARTEN[art]
    if bild:
        kw["image"] = symbol(bild, 16, farbe)
        kw.setdefault("compound", "left")
    if rand:
        kw.update(border_width=1, border_color=rand)
    kw.setdefault("font", schrift(13, art == "haupt"))
    kw.setdefault("text_color", farbe)
    return ctk.CTkButton(parent, text=text, command=command, height=hoehe, fg_color=flaeche,
                         hover_color=hover, corner_radius=RADIUS_BUTTON, **kw)


class Beschriftung(ctk.CTkLabel):
    """CTkLabel, das nur neu zeichnet, wenn sich wirklich etwas aendert."""

    def configure(self, require_redraw=False, **kw):
        for name in ("text", "text_color", "wraplength"):
            if name in kw and kw[name] == self.cget(name):
                del kw[name]
        if kw or require_redraw:
            super().configure(require_redraw=require_redraw, **kw)


def text(parent, inhalt="", groesse=13, fett=False, farbe=COLOR_TEXT, umbruch=False, **kw):
    """Beschriftung. umbruch=True bricht lange Texte an der jeweiligen Breite um."""
    kw.setdefault("anchor", "w")
    if umbruch:
        kw["justify"] = "left"
    label = Beschriftung(parent, text=inhalt, font=schrift(groesse, fett),
                         text_color=farbe, **kw)
    if umbruch:
        def _breite(e):
            breite = int(e.width / label._get_widget_scaling()) - 2
            if breite > 60:
                label.configure(wraplength=breite)
        tk.Misc.bind(label, "<Configure>", _breite, add="+")
    return label


def arbeitsflaeche(fenster):
    """
    (links, oben, rechts, unten) des Bildschirms mit dem Fenster, ohne Taskleiste.

    winfo_screenheight() taugt dafuer nicht: Tk merkt sich die Groesse, bevor
    CustomTkinter die Skalierung einschaltet, und liefert bei 200 % die Haelfte.
    """
    class _Info(ctypes.Structure):
        _fields_ = [("groesse", wintypes.DWORD), ("ganz", wintypes.RECT),
                    ("arbeit", wintypes.RECT), ("art", wintypes.DWORD)]
    try:
        user32 = ctypes.WinDLL("user32")
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
        user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(_Info))
        info = _Info(groesse=ctypes.sizeof(_Info))
        if user32.GetMonitorInfoW(user32.MonitorFromWindow(fenster.winfo_id(), 2), ctypes.byref(info)):
            r = info.arbeit
            return r.left, r.top, r.right, r.bottom
    except (AttributeError, OSError):
        pass
    return 0, 0, fenster.winfo_screenwidth(), fenster.winfo_screenheight()


def karte(parent, titel=None, hinweis=None):
    """Karte mit optionaler Ueberschrift und Erklaerung."""
    k = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=RADIUS_CARD)
    if titel:
        text(k, titel, 14, True).pack(fill="x", padx=18, pady=(12, 2))
    if hinweis:
        text(k, hinweis, 12, farbe=COLOR_TEXT_DIM, umbruch=True).pack(fill="x", padx=18, pady=(0, 6))
    return k


def feld(parent, platzhalter="", breite=140, hoehe=38, **kw):
    kw.setdefault("font", schrift(14))
    return ctk.CTkEntry(parent, width=breite, height=hoehe, placeholder_text=platzhalter,
                        fg_color=COLOR_FIELD, border_color=COLOR_LINE, border_width=1,
                        text_color=COLOR_TEXT, placeholder_text_color="#7c8a9b",
                        corner_radius=RADIUS_BUTTON, **kw)


def umschalter(parent, werte, command=None, hoehe=34, grund=COLOR_FIELD, **kw):
    s = ctk.CTkSegmentedButton(
        parent, values=werte, command=command, height=hoehe, font=schrift(13),
        fg_color=grund, unselected_color=grund, unselected_hover_color=COLOR_HOVER,
        selected_color=COLOR_ACCENT, selected_hover_color=COLOR_ACCENT_HOVER,
        text_color=COLOR_TEXT, corner_radius=RADIUS_BUTTON, **kw)
    s.set(werte[0])
    return s


def textfeld(parent, hoehe, groesse=12, **kw):
    t = ctk.CTkTextbox(parent, height=hoehe, font=(MONO, groesse), fg_color=COLOR_FIELD,
                       text_color=COLOR_TEXT, corner_radius=RADIUS_BUTTON, wrap="none", **kw)
    t.configure(state="disabled")
    return t


def textfeld_setzen(feld_, zeilen):
    """Inhalt ersetzen. zeilen: Text oder Liste aus Text bzw. (Text, Farbmarke)."""
    feld_.configure(state="normal")
    feld_.delete("1.0", "end")
    if isinstance(zeilen, str):
        zeilen = [zeilen]
    for i, zeile in enumerate(zeilen):
        inhalt, marke = zeile if isinstance(zeile, tuple) else (zeile, None)
        feld_.insert("end", ("\n" if i else "") + inhalt, marke)
    feld_.configure(state="disabled")


class RuhigesFenster:
    """
    Dunkle Titelleiste, ohne das Fenster dabei auszublenden.

    CustomTkinter blendet es zum Einfaerben aus, arbeitet dann alle wartenden
    Aufgaben ab und blendet es wieder ein. Oeffnet eine davon einen Dialog,
    bleibt das Fenster unsichtbar. Vor CTk oder CTkToplevel erben.
    """

    def _windows_set_titlebar_color(self, color_mode):
        try:
            if self.state() == "withdrawn":
                self.update_idletasks()  # legt den Fensterrahmen an
            an = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(int(self.wm_frame(), 16)), 20, ctypes.byref(an), ctypes.sizeof(an))
        except (AttributeError, OSError, ValueError, tk.TclError):
            pass


class Dialogfenster(RuhigesFenster, ctk.CTkToplevel):
    """
    Modales Fenster in der Mitte des Hauptfensters.

    Nach dem Aufbau fertig() aufrufen: Die Hoehe richtet sich nach dem Inhalt,
    damit bei anderer Schrift oder Skalierung nichts abgeschnitten wird.
    Escape und das Schliesskreuz rufen abbrechen() auf.
    """

    TITEL = 34  # Hoehe der Titelleiste samt Rand

    def __init__(self, parent, titel, breite=460):
        super().__init__(parent, fg_color=COLOR_BG)
        self.withdraw()  # erst zeigen, wenn alles aufgebaut ist
        self.title(titel)
        self._eltern, self._breite = parent, breite
        self.transient(parent)
        self.after(260, lambda: fenstersymbol(self))  # nach dem Symbol von CustomTkinter
        self.protocol("WM_DELETE_WINDOW", self.abbrechen)
        self.bind("<Escape>", lambda e: self.abbrechen())
        self.geometry(f"{breite}x200{self._lage(200)}")

    def _lage(self, hoehe):
        s, p = self._get_window_scaling(), self._eltern
        x = p.winfo_rootx() + (p.winfo_width() - self._breite * s) / 2
        y = p.winfo_rooty() + (p.winfo_height() - hoehe * s) / 3
        links, oben, rechts, unten = arbeitsflaeche(p)
        x = max(links, min(x, rechts - self._breite * s))
        y = max(oben, min(y, unten - (hoehe + self.TITEL) * s))
        return f"+{int(x)}+{int(y)}"

    def fertig(self, fokus=None, hoehe=None):
        self.update_idletasks()
        if hoehe is None:
            hoehe = self.winfo_reqheight() / self._get_window_scaling() + 1
        _, oben, _, unten = arbeitsflaeche(self._eltern)
        hoehe = int(min(hoehe, (unten - oben) / self._get_window_scaling() - self.TITEL))
        self.geometry(f"{self._breite}x{hoehe}{self._lage(hoehe)}")
        self.resizable(False, False)
        if self.state() == "withdrawn":
            self._windows_set_titlebar_color("dark")
            self.deiconify()
        self._sperren()
        if fokus is not None:
            self.after(120, lambda: fokus.winfo_exists() and fokus.focus_set())

    def _sperren(self):
        """Eingaben nur in diesem Fenster zulassen, sobald es zu sehen ist."""
        if self.winfo_exists():
            if self.winfo_viewable():
                self.grab_set()
            else:
                self.after(20, self._sperren)

    def abbrechen(self):
        self.destroy()

    def kopf(self, titel, hinweis=None, farbe=COLOR_TEXT):
        text(self, titel, 18, True, farbe).pack(fill="x", padx=28, pady=(24, 4))
        if hinweis:
            text(self, hinweis, 13, farbe=COLOR_TEXT_DIM, justify="left",
                 wraplength=self._breite - 56).pack(fill="x", padx=28, pady=(0, 10))

    def knopfzeile(self, *knoepfe):
        """Knoepfe nebeneinander: (Text, Befehl, Art), der letzte steht rechts."""
        zeile = ctk.CTkFrame(self, fg_color="transparent")
        zeile.pack(fill="x", padx=28, pady=(14, 24))
        fertige = []
        for i, (beschriftung, befehl, art) in enumerate(knoepfe):
            zeile.grid_columnconfigure(i, weight=1, uniform="k")
            k = knopf(zeile, beschriftung, befehl, art, hoehe=40)
            k.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0 if i == len(knoepfe) - 1 else 6))
            fertige.append(k)
        return fertige


def _tag_name(tag: date) -> str:
    heute = date.today()
    if tag == heute:
        return "Heute"
    if tag == heute - timedelta(days=1):
        return "Gestern"
    monat = ("Januar Februar März April Mai Juni Juli August September Oktober "
             "November Dezember").split()[tag.month - 1]
    return f"{tag.day}. {monat} {tag.year}"


class UmsatzListe(ctk.CTkFrame):
    """
    Liste der Transaktionen auf einer einzigen Zeichenflaeche.

    Gezeichnet werden nur die sichtbaren Zeilen, darum kostet eine lange Liste
    nicht mehr als eine kurze. Ein Klick auf eine Zeile ruft bei_klick(tx) auf.
    """

    ZEILE, KOPF = 62, 36

    def __init__(self, parent, bei_klick):
        super().__init__(parent, fg_color=COLOR_CARD, corner_radius=RADIUS_CARD)
        self._bei_klick = bei_klick
        self._zeilen, self._oben, self._gezeichnet = [], [0], set()
        self._leer, self._maus, self._gesamt = "", None, 0
        self._leinwand = tk.Canvas(self, bg=COLOR_CARD, highlightthickness=0, bd=0,
                                   takefocus=1, yscrollincrement=1)
        self._leiste = ctk.CTkScrollbar(self, command=self._leinwand.yview,
                                        fg_color="transparent", button_color=COLOR_LINE,
                                        button_hover_color=COLOR_TEXT_DIM)
        self._leiste.pack(side="right", fill="y", padx=(0, 4), pady=8)
        self._leinwand.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        self._leinwand.configure(yscrollcommand=self._gescrollt)
        self._leinwand.bind("<Configure>", lambda e: self._neu_zeichnen())
        self._leinwand.bind("<MouseWheel>", lambda e: self._rollen(-e.delta / 120 * 62))
        self._leinwand.bind("<Motion>", lambda e: self._zeigen(self._zeile_bei(e.y)))
        self._leinwand.bind("<Leave>", lambda e: self._zeigen(None))
        self._leinwand.bind("<Button-1>", self._geklickt)
        for taste, weite in (("Up", -62), ("Down", 62), ("Prior", -400), ("Next", 400)):
            self._leinwand.bind(f"<{taste}>", lambda e, w=weite: self._rollen(w))
        self._leinwand.bind("<Home>", lambda e: self._leinwand.yview_moveto(0))
        self._leinwand.bind("<End>", lambda e: self._leinwand.yview_moveto(1))
        self._masse()

    def _masse(self):
        self._s = s = self._get_widget_scaling()
        self._schriften = {
            "titel": ("Segoe UI Semibold", -int(14 * s)), "klein": ("Segoe UI", -int(12 * s)),
            "betrag": ("Segoe UI Semibold", -int(14 * s)), "tag": ("Segoe UI Semibold", -int(12 * s)),
        }
        self._mass = tkfont.Font(root=self, font=self._schriften["klein"])

    def _set_scaling(self, *args, **kw):
        super()._set_scaling(*args, **kw)
        self._masse()
        self.setzen([z[1] for z in self._zeilen if z[0] == "tx"], self._leer, halten=True)

    # ── Inhalt ──

    def setzen(self, umsaetze, leertext="", halten=False):
        """Neue Liste anzeigen. halten: Leseposition beibehalten."""
        stelle = self._leinwand.canvasy(0) if halten else 0
        self._leer, self._zeilen, self._oben = leertext, [], [0]
        letzter = None
        for tx in umsaetze:
            tag = _tag_name(datetime.fromtimestamp(tx["timestamp"]).date()) \
                if tx.get("timestamp", 0) > 0 else "Ohne Datum"
            if tag != letzter:
                self._anhaengen("tag", tag, self.KOPF)
                letzter = tag
            self._anhaengen("tx", tx, self.ZEILE)
        self._gesamt = self._oben[-1]
        self._leinwand.configure(scrollregion=(0, 0, 1, max(1, self._gesamt)))
        self._leinwand.yview_moveto(stelle / self._gesamt if self._gesamt else 0)
        self._neu_zeichnen()

    def _anhaengen(self, art, inhalt, hoehe):
        self._zeilen.append((art, inhalt))
        self._oben.append(self._oben[-1] + int(hoehe * self._s))

    # ── Zeichnen ──

    def _gescrollt(self, von, bis):
        self._leiste.set(von, bis)
        self._zeichnen()

    def _rollen(self, weite):
        if self._gesamt > self._leinwand.winfo_height():
            self._leinwand.yview_scroll(int(weite * self._s), "units")
        return "break"

    def _neu_zeichnen(self):
        self._leinwand.delete("all")
        self._gezeichnet.clear()
        self._maus = None
        if self._zeilen:
            self._zeichnen()
        elif self._leer:
            self._leinwand.create_text(
                self._leinwand.winfo_width() // 2, int(90 * self._s), text=self._leer,
                fill=COLOR_TEXT_DIM, font=self._schriften["titel"], justify="center",
                width=int(self._leinwand.winfo_width() * .8))

    def _zeichnen(self):
        if not self._zeilen:
            return
        oben = self._leinwand.canvasy(0)
        erste = max(0, bisect_right(self._oben, oben) - 1)
        letzte = min(len(self._zeilen), bisect_left(self._oben, oben + self._leinwand.winfo_height()))
        soll = set(range(erste, letzte))
        for i in self._gezeichnet - soll:
            self._leinwand.delete(f"z{i}")
        for i in soll - self._gezeichnet:
            (self._kopf if self._zeilen[i][0] == "tag" else self._zeile)(i)
        self._gezeichnet = soll

    def _kopf(self, i):
        s, c = self._s, self._leinwand
        c.create_text(int(12 * s), self._oben[i + 1] - int(8 * s), text=self._zeilen[i][1], anchor="sw",
                      fill=COLOR_TEXT_DIM, font=self._schriften["tag"], tags=f"z{i}")

    def _kuerzen(self, inhalt, breite):
        if self._mass.measure(inhalt) <= breite:
            return inhalt
        while inhalt and self._mass.measure(inhalt + "…") > breite:
            inhalt = inhalt[:-1]
        return inhalt + "…"

    def _zeile(self, i):
        tx, s, c, t = self._zeilen[i][1], self._s, self._leinwand, f"z{i}"
        oben, unten, breite = self._oben[i], self._oben[i + 1], c.winfo_width()
        mitte = (oben + unten) // 2
        c.create_rectangle(0, oben, breite, unten, width=0, fill=COLOR_CARD, tags=(t, f"g{i}"))
        c.create_line(int(58 * s), unten - 1, breite - int(12 * s), unten - 1, fill=COLOR_LINE, tags=t)
        art = tx.get("direction", "unknown")
        c.create_image(int(12 * s), mitte, anchor="w", tags=t, image=richtungsbild(art, int(34 * s)))
        c.create_text(int(58 * s), mitte - int(1 * s), anchor="sw", fill=COLOR_TEXT, tags=t,
                      font=self._schriften["titel"], text=tx.get("titel", ""))
        c.create_text(breite - int(14 * s), mitte - int(1 * s), anchor="se", tags=t,
                      font=self._schriften["betrag"], text=tx.get("betrag", ""),
                      fill=COLOR_SUCCESS if art == "received" else COLOR_TEXT)
        x = int(58 * s)
        unter = tx.get("kurz", "")
        c.create_text(x, mitte + int(3 * s), anchor="nw", tags=t, font=self._schriften["klein"],
                      text=unter, fill=COLOR_WARNING if tx.get("offen") or tx.get("fehlschlag") else COLOR_TEXT_DIM)
        notiz = tx.get("notiz")
        if notiz:
            x += self._mass.measure(unter) + int(10 * s)
            platz = breite - int(14 * s) - x
            c.create_text(x, mitte + int(3 * s), anchor="nw", tags=t, font=self._schriften["klein"],
                          text=self._kuerzen("· " + notiz.replace("\n", " "), platz), fill="#5fd6c7")

    # ── Maus ──

    def _zeile_bei(self, y):
        i = bisect_right(self._oben, self._leinwand.canvasy(y)) - 1
        return i if 0 <= i < len(self._zeilen) and self._zeilen[i][0] == "tx" else None

    def _zeigen(self, i):
        if i == self._maus:
            return
        if self._maus is not None:
            self._leinwand.itemconfigure(f"g{self._maus}", fill=COLOR_CARD)
        if i is not None:
            self._leinwand.itemconfigure(f"g{i}", fill=COLOR_HOVER)
        self._leinwand.configure(cursor="hand2" if i is not None else "")
        self._maus = i

    def _geklickt(self, ereignis):
        self._leinwand.focus_set()
        i = self._zeile_bei(ereignis.y)
        if i is not None:
            self._bei_klick(self._zeilen[i][1])
