# Regressionstests fuer v0.9.15, Oberflaeche. Offline. Die Fenstertests brauchen
# einen Bildschirm und werden sonst uebersprungen.
# Ausfuehren:  python -m unittest tests.test_v0915_gui -v

import os
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wallet_gui
from src.exchange.xt_client import OrderUnklar
from src.ui.bausteine import Beschriftung
from src.wallet.doi_wallet import DoiWallet
from src.wallet.fehler import VersandUnklar
from wallet_gui import WalletApp

ABANDON = " ".join(["abandon"] * 11 + ["about"])
TRON = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TRON_2 = "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8"


LADEN = WalletApp._load_exchange_data  # TestFenster ersetzt sie


def _ausgang(adresse, wert):
    return {"value": wert, "scriptPubKey": {"addresses": [adresse]}}


class TestBetraege(unittest.TestCase):
    """Fund 20: Fehlt eine Vorgaengertransaktion, darf kein falscher Betrag erscheinen."""

    def setUp(self):
        self.txs = {
            "zahlung": {"vin": [{"txid": "vorher", "vout": 0}], "blocktime": 5, "time": 5,
                        "vout": [_ausgang("fremd", 30), _ausgang("ich", 69.99)]},
            "vorher": {"vin": [], "blocktime": 1, "vout": [_ausgang("ich", 100)]}}
        self.abrufe = []

    def _laufen(self, fetch, verlauf=("zahlung",)):
        app = SimpleNamespace(_tx_cache={}, _find_doi_tx_fetch=lambda wm: fetch, HISTORY_DISPLAY_LIMIT=200,
                              _collect_doi_addresses=lambda wm, raw: {"ich"}, _block_heights={})
        app._enrich_doi_history = lambda *a, **k: WalletApp._enrich_doi_history(app, *a, **k)
        doi = SimpleNamespace(get_history=lambda: [{"tx_hash": h, "height": 9} for h in verlauf],
                              last_history_complete=True,
                              electrum=SimpleNamespace(get_tip=lambda: {"height": 9}))
        return WalletApp._fetch_history_data(app, SimpleNamespace(doi=doi, tron=None, eth=None))

    def _fetch(self, fehlt=(), einmal=()):
        einmal = set(einmal)

        def fetch(txid):
            self.abrufe.append(txid)
            if txid in fehlt or txid in einmal:
                einmal.discard(txid)
                raise ConnectionError("weg")
            return self.txs[txid]
        return fetch

    def test_zahlung_wird_nicht_zum_eingang(self):
        daten = self._laufen(self._fetch(fehlt=["vorher"]))
        self.assertEqual((daten["doi"][0]["direction"], daten["doi"][0]["value"]), ("unknown", 0))
        self.assertEqual(daten["_incomplete"], ["DOI"])

    def test_ein_aussetzer_wird_wiederholt(self):
        daten = self._laufen(self._fetch(einmal=["vorher"]))
        self.assertEqual(daten["doi"][0]["direction"], "sent")
        self.assertAlmostEqual(daten["doi"][0]["value"], 30.01)
        self.assertEqual(daten["_incomplete"], [])

    def test_toter_server_haelt_nicht_auf(self):
        verlauf = [f"t{i}" for i in range(150)]
        daten = self._laufen(self._fetch(fehlt=verlauf), verlauf)
        self.assertEqual(len(daten["doi"]), 150)
        self.assertEqual(daten["_incomplete"], ["DOI"])
        self.assertLess(len(self.abrufe), 6)

    def test_einzelne_fehlende_sperren_den_rest_nicht(self):
        """Der Server antwortet, kennt aber einige Vorgaenger nicht."""
        verlauf = [f"t{i}" for i in range(20)]
        for h in verlauf:
            self.txs[h] = {"vin": [], "blocktime": 5, "time": 5, "vout": [_ausgang("ich", 1)]}

        def fetch(txid):
            if int(txid[1:]) < 10:
                raise RuntimeError("No such transaction")
            return self.txs[txid]
        daten = self._laufen(fetch, verlauf)
        self.assertEqual(sum(not z.get("luecke") for z in daten["doi"]), 10)
        # Einzelne Aussetzer der Leitung zaehlen nur, wenn sie aufeinander folgen
        daten = self._laufen(self._fetch(einmal=verlauf), verlauf)
        self.assertEqual(daten["_incomplete"], [])

    def test_bekannter_betrag_bleibt_stehen(self):
        alt = {"doi": [{"hash": "a", "direction": "sent", "value": 3}], "_incomplete": []}
        slot = {"wm": SimpleNamespace(eth=None), "hist_data": alt}
        app = SimpleNamespace(
            _wallet_slots=[slot], _active_slot=0, _hist_gen=1, _hist_loading=True, _hist_data=alt,
            _safe_after=lambda ms, cb: cb(), _update_hist_status=lambda text: None,
            _render_history=lambda keep_scroll: None,
            _fetch_history_data=lambda *a, **k: {
                "doi": [{"hash": "a", "direction": "unknown", "value": 0, "luecke": True}],
                "_incomplete": ["DOI"]})
        WalletApp._load_history(app, 0, 1)
        self.assertEqual(slot["hist_data"]["doi"], alt["doi"])


class TestSlots(unittest.TestCase):
    def test_wechsel_ueberschreibt_keine_neuen_salden(self):
        """Fund 70: Ein laufender Abruf schreibt in den Slot, der Wechsel darf das nicht verwerfen."""
        slot = {"balances": {"doi": 5}, "bal_status": {"doi": "ok"}, "doi_connected": True, "price_doi": 2}
        ziel = slot["balances"]
        app = SimpleNamespace(_wallet_slots=[slot], wm=1, xt=None, _balances={"doi": 0}, _bal_status={},
                              _doi_connected=False, _price_doi=0.0, _hist_data={})
        WalletApp._save_slot_state(app, 0)
        ziel["doi"] = 7
        self.assertEqual((slot["balances"]["doi"], slot["bal_status"], slot["doi_connected"],
                          slot["price_doi"]), (7, {"doi": "ok"}, True, 2))


class TestKurs(unittest.TestCase):
    """Fund 48: Ein Wochen alter Kurs ist kein Gesamtwert."""

    def _app(self, kurs):
        slot = {}
        WalletApp._kurs_merken(slot, kurs)
        app = SimpleNamespace(_tag=WalletApp._tag, _daily_limit_eur=1, _get_today_sent_eur=lambda: 0,
                              _rueckfrage=mock.Mock(return_value=False))
        WalletApp._kurs_uebernehmen(app, slot)
        app._estimate_eur_value = lambda a, c: WalletApp._estimate_eur_value(app, a, c)
        return app

    def test_alter_kurs(self):
        app = self._app({"price": 0.018, "stand": 1795000000, "veraltet": True})
        self.assertIsNone(WalletApp._wert_usdt(app, "DOI", 100))
        WalletApp._check_daily_limit(app, 1000, "DOI")
        self.assertIn("DOI-Kurs vom", app._rueckfrage.call_args[0][1])

    def test_alter_kurs_ohne_zeit_gilt_nicht(self):
        app = self._app({"price": 0.018, "stand": 0, "veraltet": True})
        self.assertEqual(app._price_doi, 0)
        self.assertIsNone(WalletApp._wert_usdt(app, "DOI", 100))

    def test_frischer_kurs(self):
        app = self._app({"price": 0.02, "stand": time.time(), "veraltet": False})
        self.assertAlmostEqual(WalletApp._wert_usdt(app, "DOI", 100), 2)


class TestDateien(unittest.TestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.ordner = Path(ordner.name)
        ersatz = mock.patch.object(wallet_gui, "_config_path", lambda: self.ordner / "config" / "config.yaml")
        ersatz.start()
        self.addCleanup(ersatz.stop)

    def _schreibe(self, inhalt):
        ziel = self.ordner / "config" / "config.yaml"
        ziel.parent.mkdir(exist_ok=True)
        ziel.write_bytes(inhalt)
        return ziel

    def test_datei_mit_bom_und_umlauten(self):
        """Fund 2: Mit Windows-Editor gespeicherte Einstellungen gingen verloren."""
        self._schreibe("# Grüße\nsafety:\n  daily_limit_eur: 50\n".encode("utf-8-sig"))
        self.assertEqual(wallet_gui.load_config()["safety"]["daily_limit_eur"], 50)

    def test_unlesbare_datei_bleibt_erhalten(self):
        inhalt = b"safety:\n  daily_limit_eur: [50\n"
        ziel = self._schreibe(inhalt)
        self.assertEqual(wallet_gui.load_config(), {})
        self.assertTrue(wallet_gui._konfig_fehler)
        self.assertFalse(wallet_gui.save_config({"safety": {"daily_limit_eur": 0}}))
        self.assertEqual(ziel.read_bytes(), inhalt)

    def test_zertifikate_nach_inhalt(self):
        """Fund 86: Gleich grosse, aber geaenderte Buendel wurden nicht uebernommen."""
        quelle = self.ordner / "neu.pem"
        quelle.write_bytes(b"NEU")
        alt = self.ordner / wallet_gui.APP_NAME / "cacert.pem"
        alt.parent.mkdir()
        alt.write_bytes(b"ALT")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.ordner)}), \
                mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch("certifi.where", return_value=str(quelle)):
            wallet_gui.ensure_persistent_ca_bundle()
        self.assertEqual(alt.read_bytes(), b"NEU")
        self.assertEqual(os.listdir(alt.parent), ["cacert.pem"])


class TestFenster(unittest.TestCase):
    """Echtes Hauptfenster in einem leeren Ordner, ohne Netz."""

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as e:
            raise unittest.SkipTest(f"kein Bildschirm: {e}")
        alt, ordner = os.getcwd(), tempfile.TemporaryDirectory()
        cls.addClassCleanup(ordner.cleanup)
        cls.addClassCleanup(os.chdir, alt)
        os.chdir(ordner.name)
        for n in ("_startup", "_validate_unconfirmed_async", "_load_exchange_data", "_load_balances",
                  "_refresh_history_async", "_save_daily_sends"):
            e = mock.patch.object(WalletApp, n, lambda self, *a, **k: None)
            e.start()
            cls.addClassCleanup(e.stop)
        cls.app = WalletApp()
        cls.app.update()

    @classmethod
    def tearDownClass(cls):
        for aufgabe in cls.app.tk.splitlist(cls.app.tk.call("after", "info")):
            cls.app.tk.call("after", "cancel", aufgabe)
        cls.app.destroy()

    def setUp(self):
        a = self.app
        a.wm = a._wallet_slots[0]["wm"] = self.wm = mock.Mock(eth=None)
        self.wm.primary_addresses = {}
        self.wm.versand_vorbereiten.return_value = {
            "gebuehr": 1.5, "waehrung": "TRX", "geschaetzt": True, "hoch": False, "hoechstens": 3.0,
            "hinweise": []}
        self.wm.send.return_value = {"txid": "ab" * 32}
        a._daily_sends, a._preis_alt, a._price_doi = {}, 0, 0.0
        a._verbucht.clear()

    def _bis(self, fertig):
        """Laesst die Hauptschleife laufen: nur so erreichen Hintergrundfaeden das Fenster."""
        ende = time.time() + 10

        def nachsehen():
            if fertig() or time.time() > ende:
                self.app.quit()
            else:
                self.app.after(10, nachsehen)
        self.app.after(0, nachsehen)
        self.app.mainloop()
        self.assertTrue(fertig(), "Zeit abgelaufen")

    def _senden(self, adresse=TRON_2, betrag="5"):
        a = self.app
        a._show_page("send")
        a._send_chain.set("USDT")
        a._balances["usdt"] = 100
        a._send_addr.delete(0, "end")
        a._send_addr.insert(0, adresse)
        a._send_amount.delete(0, "end")
        a._send_amount.insert(0, betrag)
        with mock.patch.object(wallet_gui, "PasswordConfirmDialog") as dialog:
            dialog.return_value.get_input.return_value = "geheim"
            a._do_send()
            self._bis(lambda: not a._send_vorbereitung and not a._send_in_progress)
            self._bis(lambda: a._send_btn.cget("state") == "normal")
        return dialog, a._send_status.cget("text")

    def test_gebuehr_steht_vor_dem_passwort(self):
        """Fund 33"""
        dialog, status = self._senden()
        self.assertIn("etwa 1,5 TRX, höchstens 3 TRX", dialog.call_args[1]["message"])
        self.wm.send.assert_called_once_with("USDT", TRON_2, 5.0, max_gebuehr=3.0)
        self.assertIn("Gesendet", status)

    def test_hohe_gebuehr_fragt_nach(self):
        self.wm.versand_vorbereiten.return_value["hoch"] = True
        with mock.patch.object(self.app, "_rueckfrage", return_value=False) as frage:
            dialog, status = self._senden()
        frage.assert_called_once()
        self.assertNotIn("billiger", frage.call_args[0][1])  # gilt nur fuer Ethereum
        dialog.assert_not_called()
        self.wm.send.assert_not_called()

    def test_unklarer_versand(self):
        """Fund 31: wie gesendet verbuchen, Formular leeren, warnen."""
        self.wm.send.side_effect = VersandUnklar("cd" * 32, "USDT")
        _, status = self._senden()
        self.assertIn("nicht erneut senden", status)
        self.assertEqual(self.app._send_addr.get(), "")
        self.assertEqual(self.app._get_today_sent_eur(), 5)
        # Dieselbe Transaktion noch einmal uebertragen ist keine zweite Zahlung
        self.wm.send.side_effect, self.wm.send.return_value = None, {"txid": "cd" * 32}
        self.wm.versand_vorbereiten.return_value["wiederholt"] = "cd" * 32
        with mock.patch.object(self.app, "_check_daily_limit", return_value=True) as limit:
            self._senden()
            limit.assert_not_called()
            self.wm.versand_vorbereiten.return_value["wiederholt"] = "ef" * 32  # noch nicht verbucht
            self._senden()
            limit.assert_called_once()
        self.assertEqual(self.app._get_today_sent_eur(), 5)

    def test_ungeklaertes_wird_nur_wiederholt(self):
        """Fund 31: dieselbe Sendung noch einmal, nie eine zweite."""
        for antwort in (False, True):
            self.wm.versand_vorbereiten.side_effect = VersandUnklar("cd" * 32, "USDT")
            with mock.patch.object(self.app, "_rueckfrage", return_value=antwort) as frage:
                dialog, status = self._senden()
            frage.assert_called_once()
            dialog.assert_not_called()
            self.assertIn("Übertragen" if antwort else "nicht erneut senden", status)
        self.wm.erneut_uebertragen.assert_called_once_with("USDT", "cd" * 32)
        self.wm.send.assert_not_called()

    def test_gesperrter_empfaenger(self):
        """Fund 36: USDT an den USDT-Vertrag sind verloren."""
        _, status = self._senden(adresse=TRON)
        self.assertTrue(status.startswith("❌"))
        self.wm.versand_vorbereiten.assert_not_called()
        self.app._pruefe_eingabe()
        self.assertNotIn("Gültige Adresse", self.app._send_addr_info.cget("text"))

    def test_falsches_passwort_und_fehler_beim_vorbereiten(self):
        self.wm.verify_password.return_value = False
        self.assertIn("Falsches Passwort", self._senden()[1])
        self.wm.versand_vorbereiten.side_effect = ValueError("Zu wenig TRX")
        self.assertIn("Zu wenig TRX", self._senden()[1])
        self.wm.send.assert_not_called()

    def test_empfangsadresse_bleibt_bis_zum_knopfdruck(self):
        """Fund 19"""
        self.wm.doi = DoiWallet()
        self.wm.doi.restore(ABANDON)
        gesehen = set()
        for _ in range(5):
            self.app._show_page("dashboard")
            self.app._show_page("receive")
            gesehen.add(self.app._recv_adressen["doi"])
        self.assertEqual(len(gesehen), 1)
        self.app._update_receive_page(generate_new=True)
        self.assertNotIn(self.app._recv_adressen["doi"], gesehen)

    def test_gescheiterte_sendung_ist_erkennbar(self):
        """Fund 37"""
        zeile = self.app._tx_beschreiben({
            "hash": "0x1", "symbol": "wDOI", "direction": "sent", "value": 10, "timestamp": 5, "block": 3,
            "confirmed": True, "fehlschlag": "Fehlgeschlagen, nichts übertragen"})
        self.assertIn("gescheitert", zeile["titel"])
        self.assertIn("Fehlgeschlagen", zeile["kurz"])
        self.app._block_heights["eth"] = 5
        zeile = self.app._tx_beschreiben({
            "hash": "0x1", "symbol": "ETH", "value": 1, "timestamp": 5, "block": 3, "fehlschlag": "Gescheitert"})
        self.assertTrue(zeile["kurz"].endswith("Gescheitert"), zeile["kurz"])
        self.assertNotIn("−", zeile["betrag"])

    def test_order_ohne_antwort_behaelt_ihre_kennung(self):
        """Fund 47"""
        a, xt = self.app, mock.Mock(has_credentials=True)
        xt.neue_kennung.side_effect = ["k1", "k2"]
        xt.place_limit_order.side_effect = OrderUnklar("k1")
        xt.suche_order.return_value = None
        a.xt = xt
        a._show_page("exchange")
        a._order_side.set("Kaufen")
        a._order_quantity.insert(0, "10")
        a._order_price.insert(0, "0,02")

        def _order():
            with mock.patch.object(wallet_gui, "PasswordConfirmDialog") as dialog:
                dialog.return_value.get_input.return_value = "geheim"
                a._place_order()
                self.assertEqual(a._order_btn.cget("state"), "disabled")
                self._bis(lambda: a._order_btn.cget("state") == "normal")
            return a._order_status.cget("text")

        self.assertIn("nicht geantwortet", _order())
        xt.suche_order.return_value = {"order_id": "77", "status": "NEW"}
        text = _order()
        self.assertIn("#77", text)
        self.assertIn("keine neue gesendet", text)
        self.assertEqual(xt.place_limit_order.call_count, 1)  # gefunden statt neu gesendet
        self.assertEqual(a._order_unklar, {})
        # Gefunden, aber nicht mehr gueltig: kein Erfolg melden
        xt.suche_order.return_value = None
        xt.neue_kennung.side_effect = ["k3"]
        _order()
        xt.suche_order.return_value = {"order_id": "78", "status": "CANCELED", "filled": 2.0}
        text = _order()
        self.assertIn("CANCELED", text)
        self.assertIn("Ausgeführt: 2,00 DOI", text)
        self.assertNotIn(wallet_gui.OK, text)

    def test_schliessen_waehrend_einer_order_fragt_nach(self):
        self.app._order_laeuft = True
        try:
            with mock.patch("tkinter.messagebox.askyesno", return_value=False) as frage:
                self.app._on_close()
            frage.assert_called_once()
            self.assertFalse(self.app._closing)
        finally:
            self.app._order_laeuft = False

    def test_handel_ruht(self):
        """Der Stand gilt auch ohne Kurs und aendert sich nur bei klarer Antwort."""
        a, xt = self.app, mock.Mock(has_credentials=False)
        xt.get_ticker.side_effect = RuntimeError("SYMBOL_001")
        a.xt = xt
        a._show_page("exchange")
        a._order_status.configure(text="Order #5 aufgegeben")
        for gelistet, zustand in ((False, "disabled"), (None, "disabled"), (True, "normal"), (None, "normal")):
            xt.ist_gelistet.return_value = gelistet
            LADEN(a)
            self._bis(lambda: a._order_btn.cget("state") == zustand)
            a.update()
            self.assertEqual(a._order_btn.cget("state"), zustand)
            self.assertEqual("nicht an" in a._order_total.cget("text"), zustand == "disabled")
        self.assertIn("#5", a._order_status.cget("text"))  # Meldung zur Order bleibt stehen

    def test_kursfehler_wartet_nicht_auf_den_handelsstatus(self):
        a, xt, weiter = self.app, mock.Mock(has_credentials=False), threading.Event()
        xt.get_ticker.side_effect = ConnectionError("Zeitüberschreitung")
        xt.ist_gelistet.side_effect = lambda: weiter.wait(5) and None
        a.xt = xt
        a._show_page("exchange")
        a._xt_price_label.configure(text="alt")
        faden = threading.Thread(target=LADEN, args=(a,))
        faden.start()
        try:
            self._bis(lambda: a._xt_price_label.cget("text") != "alt")
            self.assertEqual(a._xt_price_label.cget("text"), "Kurs nicht abrufbar")
            self.assertTrue(faden.is_alive())
        finally:
            weiter.set()
            faden.join(5)

    def test_seitenaufbau_ohne_breitensuche(self):
        """Umbrechende Texte kennen ihre Breite sofort, sonst dauert der Aufbau Sekunden."""
        a, breiten, echt = self.app, [], Beschriftung.configure

        def zaehlen(label, require_redraw=False, **kw):
            if "wraplength" in kw:
                breiten.append(kw["wraplength"])
            echt(label, require_redraw=require_redraw, **kw)
        a._show_page("dashboard")
        for seite in ("settings", "exchange"):
            alt = a._pages.pop(seite, None)
            if alt:
                alt.destroy()
            breiten.clear()
            with mock.patch.object(Beschriftung, "configure", zaehlen):
                a._seite(seite)
                a.update_idletasks()
            self.assertGreater(len(breiten), 0)
            self.assertLess(len(breiten), 20, (seite, breiten))

    def test_unlesbares_secret_laesst_sich_loeschen(self):
        a = self.app
        a._show_page("settings")
        with mock.patch.object(wallet_gui, "load_config", return_value={"xt_com": {"api_key": "", "api_secret": ""}}), \
                mock.patch.object(wallet_gui, "save_config", return_value=True) as sichern:
            a._save_api_keys()
        self.assertIsNone(sichern.call_args[0][0]["xt_com"]["api_secret"])

    def test_nachsuche_laeuft_bis_sie_gelingt(self):
        """Fund 1 und 18"""
        doi = SimpleNamespace(nachsuche_noetig=True, electrum=SimpleNamespace(is_connected=True))
        versuche = []

        def nachsuche():
            versuche.append(1)
            if len(versuche) < 3:
                raise ConnectionError("weg")
            doi.nachsuche_noetig = False
            return True
        slot = self.app._wallet_slots[0]
        slot["wm"] = SimpleNamespace(doi=doi, nachsuche=nachsuche)
        with mock.patch.object(wallet_gui.time, "sleep") as pause:
            faden = threading.Thread(target=self.app._nachsuchen, args=([slot],))
            faden.start()
            faden.join(5)
        self.assertEqual([c.args[0] for c in pause.call_args_list], [30, 60])
        self.assertEqual(len(versuche), 3)
        self.assertTrue(slot["doi_connected"])
        self.wm.doi = DoiWallet()
        self.wm.doi.restore(ABANDON)
        slot["wm"] = self.wm
        self.app._show_page("receive")
        with mock.patch.object(self.app, "_update_receive_page") as empfang:
            self.app._slot_anzeigen(slot)
        self.assertTrue(self.app._doi_connected)
        empfang.assert_called_once()


if __name__ == "__main__":
    unittest.main()
