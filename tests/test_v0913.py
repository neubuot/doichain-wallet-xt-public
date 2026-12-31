# Regressionstests fuer v0.9.13: neue Oberflaeche. Offline. Die Fenstertests
# brauchen einen Bildschirm und werden sonst uebersprungen.
# Ausfuehren:  python -m unittest tests.test_v0913 -v

import os
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wallet_gui
from src.ui.bausteine import Dialogfenster, UmsatzListe, arbeitsflaeche
from src.ui.theme import zahl, zahl_genau, zahl_lesen
from src.wallet import seed_manager
from src.wallet.wallet_manager import WalletManager
from wallet_gui import WalletApp

ABANDON = " ".join(["abandon"] * 11 + ["about"])


class TestZahlen(unittest.TestCase):
    def test_eingabe(self):
        for text, wert in (("12", 12), ("12,5", 12.5), ("12.5", 12.5), (",5", .5), (" 1 000,25 ", 1000.25)):
            with self.subTest(text):
                self.assertEqual(zahl_lesen(text), wert)

    def test_mehrdeutiges_wird_abgelehnt(self):
        for text in ("", "1.000,50", "1,000.50", "1.000.000", "-5", "+5", "nan", "inf", "1e5", "9" * 400, "x"):
            with self.subTest(text), self.assertRaises(ValueError):
                zahl_lesen(text)

    def test_anzeige(self):
        self.assertEqual(zahl(1234567.5).replace("\u202f", " "), "1 234 567,50")
        self.assertEqual(zahl(0.00000001), "0,00000001")
        self.assertEqual(zahl(0), "0,00")

    def test_bestaetigung_zeigt_den_eingegebenen_betrag(self):
        for text in ("0,00000001", "100", "0,1", "1234567,12345678", "2,5"):
            with self.subTest(text):
                self.assertEqual(zahl_lesen(zahl_genau(zahl_lesen(text))), zahl_lesen(text))


class TestKern(unittest.TestCase):
    def test_modulare_inverse(self):
        p = seed_manager.SECP256K1_P
        for a in (1, 2, 12345, p - 1, -7):
            self.assertEqual(a * seed_manager._modinv(a, p) % p, 1)
        with self.assertRaises(ValueError):
            seed_manager._modinv(0, p)

    def test_bekannter_schluessel(self):
        # 2*G auf secp256k1
        self.assertEqual(
            seed_manager.privkey_to_pubkey((2).to_bytes(32, "big")).hex(),
            "02c6047f9441ed7d6d3045406e95c07cd85c778e4b8cef3ca7abac09b95c709ee5")

    def test_wallet_oeffnen_wartet_nicht_auf_ethereum(self):
        with mock.patch("src.wallet.eth_wallet.EthWallet.connect") as connect:
            wm = WalletManager()
            wm.restore(ABANDON, "nur-test1")
            connect.assert_not_called()
            self.assertEqual(wm.primary_addresses["eth"], "0x9858EfFD232B4033E47d90003D41EC34EcaEda94")
            wm.connect_eth()
            connect.assert_called_once()


class TestWalletsFinden(unittest.TestCase):
    def _finden(self, vorhanden, bekannt=None):
        app = SimpleNamespace(_wallet_slots=[{"dat_file": bekannt}, {"dat_file": None}, {"dat_file": None}])
        with mock.patch("wallet_gui.os.path.exists", lambda p: p in vorhanden):
            WalletApp._wallets_finden(app)
        return [s["dat_file"] for s in app._wallet_slots]

    def test_dateien_ohne_tab_config(self):
        self.assertEqual(self._finden(["wallet-1.dat", "wallet-3.dat"]), ["wallet-1.dat", "wallet-3.dat", None])
        self.assertEqual(self._finden(["wallet.dat", "wallet-1.dat"]), ["wallet.dat", "wallet-1.dat", None])

    def test_bekannte_zuordnung_bleibt(self):
        self.assertEqual(self._finden(["wallet.dat", "wallet-1.dat"], "eigenes.dat"), ["eigenes.dat", None, None])


class TestSenden(unittest.TestCase):
    def test_keine_zweite_sendung_waehrend_der_ersten(self):
        # Nur _send_in_progress ist gesetzt: Jeder weitere Zugriff waere ein AttributeError
        self.assertIsNone(WalletApp._do_send(SimpleNamespace(_send_in_progress=True)))


class TestVerlauf(unittest.TestCase):
    def test_unfertige_liste_kommt_nicht_in_den_export(self):
        fertig = {"doi": [{"hash": "a"}], "usdt": [{"hash": "b"}], "_incomplete": []}
        slot = {"hist_data": fertig}
        app = SimpleNamespace(
            _wallet_slots=[slot], wm=None, xt=None, _balances={}, _bal_status={}, _doi_connected=False,
            _price_doi=0.0, _hist_data={"doi": [{"hash": "a"}]})
        WalletApp._save_slot_state(app, 0)
        self.assertEqual(slot["hist_data"], fertig)

    def test_nachladen_behaelt_schon_gezeigtes(self):
        gezeigt = []
        app = SimpleNamespace(
            _wallet_slots=[{"wm": 1, "hist_data": {}}], _active_slot=0, _hist_gen=2, _hist_loading=True,
            _hist_data={"doi": [{"hash": "d1"}], "wdoi": [{"hash": "w1"}]},
            _update_hist_status=lambda text: None, _safe_after=lambda ms, cb: cb())
        app._render_history = lambda keep_scroll: gezeigt.append(dict(app._hist_data))

        def fetch(wm, full, status_cb, chain_cb):
            neu = {"doi": [{"hash": "d2"}, {"hash": "d1"}]}
            chain_cb("doi", neu)
            return {**neu, "wdoi": [{"hash": "w1"}], "_incomplete": []}
        app._fetch_history_data = fetch
        WalletApp._load_history(app, 0, 2)
        self.assertTrue(all("wdoi" in stand for stand in gezeigt))


class TestFenster(unittest.TestCase):
    """Echtes Hauptfenster in einem leeren Ordner, ohne Netz."""

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as e:
            raise unittest.SkipTest(f"kein Bildschirm: {e}")
        cls._alt, cls._ordner = os.getcwd(), tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._ordner.cleanup)
        cls.addClassCleanup(os.chdir, cls._alt)
        os.chdir(cls._ordner.name)
        cls._ersatz = [mock.patch.object(WalletApp, n, lambda self, *a, **k: None)
                       for n in ("_startup", "_validate_unconfirmed_async", "_load_exchange_data")]
        for e in cls._ersatz:
            e.start()
        cls.app = WalletApp()
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        for aufgabe in cls.app.tk.splitlist(cls.app.tk.call("after", "info")):
            cls.app.tk.call("after", "cancel", aufgabe)
        cls.app.destroy()
        for e in cls._ersatz:
            e.stop()

    def _warten(self, sekunden):
        ende = time.time() + sekunden
        while time.time() < ende:
            self.app.update()
            time.sleep(.01)

    def test_hauptfenster_steht_hinter_dem_startdialog(self):
        # Oeffnete der Startdialog, waehrend CustomTkinter das Hauptfenster zum
        # Einfaerben ausgeblendet hatte, blieb es bis zum Schliessen unsichtbar.
        gesehen = []

        def start():
            dialog = Dialogfenster(self.app, "Start")
            dialog.fertig()
            self.app.after(300, lambda: (gesehen.append(self.app.winfo_viewable()), dialog.destroy()))
            self.app.wait_window(dialog)
            self.app.quit()
        self.app.after(0, start)
        self.app.mainloop()
        self.assertEqual(gesehen, [1])

    def test_dialog_bleibt_sichtbar(self):
        # CustomTkinter blendet Fenster zum Einfaerben aus. Nach zwei fertig()
        # kurz hintereinander blieb der Dialog unsichtbar und sperrte das Programm.
        dialog = Dialogfenster(self.app, "Test")
        dialog.kopf("Test")
        dialog.fertig()
        dialog.fertig()
        for _ in range(8):
            self._warten(.05)
            self.assertEqual(dialog.state(), "normal")
        self.assertTrue(dialog.winfo_viewable())
        self.assertEqual(self.app.grab_current(), dialog)
        dialog.destroy()

    def test_dialog_zeigt_seinen_ganzen_inhalt(self):
        dialog = wallet_gui.SeedDialog(self.app, ABANDON + " " + ABANDON)
        self._warten(.2)
        _, oben, _, unten = arbeitsflaeche(self.app)
        self.assertGreaterEqual(dialog.winfo_height(), min(dialog.winfo_reqheight(), (unten - oben) * .9))
        dialog.destroy()

    def test_verdeckte_seiten_nehmen_keine_eingaben_an(self):
        for seite in ("send", "settings", "dashboard"):
            self.app._show_page(seite)
        self.app.update()
        self.assertGreater(self.app._pages["dashboard"].winfo_x(), 0)
        for seite in ("send", "settings"):
            self.assertLess(self.app._pages[seite].winfo_x(), -1000)
            self.assertTrue(self.app._felder[seite])
            for feld, _ in self.app._felder[seite]:
                self.assertEqual(str(tk.Misc.cget(feld, "takefocus")), "0")

    def test_umsatzliste_zeichnet_nur_sichtbares(self):
        liste = UmsatzListe(self.app.content, lambda tx: None)
        liste.place(x=0, y=0, relwidth=1, relheight=1)
        self.app.update()
        jetzt = time.time()
        liste.setzen([{"timestamp": jetzt - i * 9000, "direction": "sent", "titel": str(i),
                       "betrag": "1", "kurz": ""} for i in range(3000)])
        self.app.update()
        self.assertLess(len(liste._gezeichnet), 60)
        self.assertEqual(sum(1 for art, _ in liste._zeilen if art == "tx"), 3000)
        liste._leinwand.yview_moveto(1)
        self.app.update()
        self.assertIn(len(liste._zeilen) - 1, liste._gezeichnet)
        liste.destroy()


if __name__ == "__main__":
    unittest.main()
