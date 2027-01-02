# Prueft Verwaltung, Konfiguration, Konsole, Boerse und Export der Version 0.9.15.
# Offline mit Wegwerf-Wallets in temporaeren Ordnern, es wird nichts gesendet.
# Ausfuehren:  python -m unittest tests.test_v0915_rest -v

import contextlib
import hashlib
import hmac
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests
import yaml

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))

import wallet_app
from src.exchange import xt_client
from src.utils import config as konfig
from src.utils import tx_export
from src.wallet import fehler, wallet_manager
from src.wallet.wallet_manager import WalletManager

WORTE = "abandon " * 11 + "about"
GEHEIM = "nur-ein-test-0123456789"


class ImOrdner(unittest.TestCase):
    """Eigener Arbeitsordner je Test, schnelle Schluesselableitung."""

    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.ordner = Path(ordner.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.ordner)
        kdf = mock.patch.dict(wallet_manager.DEFAULT_KDF_PARAMS, n=2 ** 12)
        kdf.start()
        self.addCleanup(kdf.stop)

    def _wallet(self, pfad="wallet.dat", passwort="passwort-eins"):
        wm = WalletManager()
        wm.create(passwort)
        wm.save(pfad)
        return wm


class TestWalletDatei(ImOrdner):
    def test_fund_1_tiefensuche_nach_wiederherstellung(self):
        """Guthaben auf Wechselgeld-Index 90 wird gefunden, auch nach einem Neustart davor."""
        def suchen(wm):
            """Verbinden wie beim Start, danach die Suche im Hintergrund."""
            ziel = wm.doi.seed_manager.get_change_address(90)
            abfrage = mock.Mock(side_effect=lambda a: [{"tx_hash": "ab", "height": 1}] if a == ziel else [])
            with mock.patch.object(wm.doi, "_query_history_with_retry", abfrage), \
                    mock.patch.object(wallet_manager.DoiWallet.connect.__globals__["ElectrumXClient"],
                                      "connect", lambda client: True), \
                    mock.patch.object(wm.doi, "_ensure_connected"):
                wm.connect_doi()
                beim_start = abfrage.call_count
                getattr(wm, "nachsuche", bool)()
            return ziel in wm.doi._watch, beim_start, abfrage.call_count

        wm = WalletManager()
        wm.restore(WORTE, "passwort-eins")
        wm.save("wallet.dat")
        for stand in ("neu", "verloren", "kaputt"):
            if stand == "verloren":
                os.remove("wallet.dat.state.json")
            elif stand == "kaputt":
                Path("wallet.dat.state.json").write_text("{kaputt")
            wm = WalletManager()
            wm.load("wallet.dat", "passwort-eins")
            gefunden, beim_start, alle = suchen(wm)
            self.assertTrue(gefunden, stand)
            self.assertEqual(beim_start, 100, stand)  # der Start bleibt so kurz wie bisher
            self.assertGreater(alle, beim_start)
        # Danach nie wieder
        wm = WalletManager()
        wm.load("wallet.dat", "passwort-eins")
        gefunden, beim_start, alle = suchen(wm)
        self.assertTrue(gefunden)
        self.assertEqual(alle, beim_start)

    def test_nachsuche_speichert_den_stand(self):
        wm = self._wallet()
        wm.doi = mock.Mock()
        wm.doi.nachsuche.return_value = True
        wm.doi.get_state.return_value = {"receive_index": 51, "deep_scan_done": True}
        self.assertIs(wm.nachsuche(), True)
        stand = json.loads(Path("wallet.dat.state.json").read_text())
        self.assertEqual(stand["doi"], {"receive_index": 51, "deep_scan_done": True})
        # Nach dem Schliessen darf eine laufende Suche den Stand nicht leeren
        wm.doi = None
        self.assertIsNone(wm.save_state())
        self.assertEqual(json.loads(Path("wallet.dat.state.json").read_text()), stand)

    def test_fund_3_fremde_datei_bleibt(self):
        self._wallet()
        vorher = Path("wallet.dat").read_bytes()
        fremd = WalletManager()
        fremd.create("passwort-zwei")
        with self.assertRaises(FileExistsError):
            fremd.save("wallet.dat")
        with self.assertRaises(FileExistsError):
            fremd.save()
        self.assertEqual(Path("wallet.dat").read_bytes(), vorher)
        # Die eigene Datei darf neu geschrieben werden, auch ueber einen anderen Pfad
        fremd.save("wallet-2.dat")
        fremd.save()
        fremd.save(self.ordner / "wallet-2.dat")
        # Ein neuer Seed gehoert nicht mehr zur alten Datei
        fremd.restore(WORTE, "passwort-drei")
        with self.assertRaises(FileExistsError):
            fremd.save("wallet-2.dat")
        fremd.save("wallet-2.dat", ueberschreiben=True)

    def test_ausgetauschte_datei_bleibt(self):
        wm = self._wallet()
        self._wallet("fremd.dat", "passwort-zwei")
        vorher = Path("fremd.dat").read_bytes()
        Path("wallet.dat").write_bytes(vorher)
        with self.assertRaises(FileExistsError):
            wm.save()
        self.assertEqual(Path("wallet.dat").read_bytes(), vorher)
        Path("wallet.dat").write_text("unlesbar")  # nichts zu verlieren
        wm.save()
        WalletManager().load("wallet.dat", "passwort-eins")

    def test_beschaedigte_datei(self):
        self._wallet()
        daten = json.loads(Path("wallet.dat").read_text())
        for inhalt in ("[]", "{", json.dumps({**daten, "salt": None}),
                       json.dumps({k: v for k, v in daten.items() if k != "tag"})):
            Path("wallet.dat").write_text(inhalt)
            with self.subTest(inhalt[:20]), self.assertRaisesRegex(ValueError, "beschädigt"):
                WalletManager().load("wallet.dat", "passwort-eins")

    def test_fund_65_passwort_gegen_das_geoeffnete_wallet(self):
        wm = self._wallet()
        self._wallet("fremd.dat", "passwort-zwei")
        os.replace("fremd.dat", "wallet.dat")
        self.assertFalse(wm.verify_password("passwort-zwei"))
        self.assertTrue(wm.verify_password("passwort-eins"))
        self.assertFalse(wm.verify_password(None))
        wm.lock()
        self.assertFalse(wm.verify_password("passwort-eins"))

    def test_passwortwechsel_ohne_speichern_gilt_nicht(self):
        wm = self._wallet()
        with mock.patch.object(wm, "save", side_effect=OSError("voll")), self.assertRaises(OSError):
            wm.change_password("passwort-eins", "passwort-zwei")
        self.assertTrue(wm.verify_password("passwort-eins"))

    def test_datei_aus_0_9_14_bleibt_lesbar(self):
        wm = self._wallet()
        Path("wallet.dat.state.json").write_text(json.dumps(
            {"version": 1, "doi": {"receive_index": 7, "change_index": 9}}))
        neu = WalletManager()
        neu.load("wallet.dat", "passwort-eins")
        self.assertEqual(neu.primary_addresses, wm.primary_addresses)
        self.assertEqual(neu.doi.get_state()["change_index"], 9)


class TestVersand(unittest.TestCase):
    AUFRUFE = {"DOI": ("doi", "send"), "TRX": ("tron", "send_trx"), "USDT": ("tron", "send_usdt"),
               "ETH": ("eth", "send_eth"), "wDOI": ("eth", "send_wdoi")}

    def setUp(self):
        self.wm = WalletManager()
        self.wm.doi, self.wm.tron, self.wm.eth = mock.Mock(), mock.Mock(), mock.Mock()
        self.wm.save_state = mock.Mock()
        self.wm.doi.send.return_value = {"status": "broadcast", "txid": "ab"}

    def test_hoechstgebuehr_kommt_an(self):
        for chain, (wallet, methode) in self.AUFRUFE.items():
            self.wm.send(chain, "an", 1.5, max_gebuehr=0.25)
            aufruf = getattr(getattr(self.wm, wallet), methode).call_args
            self.assertEqual(aufruf.args, ("an", 1.5), chain)
            self.assertEqual(aufruf.kwargs["max_gebuehr"], 0.25, chain)

    def test_fund_1_unklarer_versand_sichert_den_stand(self):
        unklar = fehler.VersandUnklar("ab", "DOI", "Zeitueberschreitung")
        self.wm.doi.send.side_effect = unklar
        with self.assertRaises(fehler.VersandUnklar) as gefangen:
            self.wm.send("DOI", "an", 1.0)
        self.assertIs(gefangen.exception, unklar)
        self.wm.save_state.assert_called_once()

    def test_vorbereiten_reicht_durch(self):
        for chain, (wallet, _) in self.AUFRUFE.items():
            ziel = getattr(self.wm, wallet).versand_vorbereiten
            for gebuehr, geschaetzt, hoechstens in (
                    (0.5, False, {"TRX": 1.5, "USDT": 30}.get(chain, 0.5)),
                    (0.5, True, {"TRX": 1.5, "USDT": 30}.get(chain, 1.0)), (40, True, 80)):
                ziel.return_value = {"gebuehr": gebuehr, "geschaetzt": geschaetzt}
                v = self.wm.versand_vorbereiten(chain.lower(), "an", 2.0)
                self.assertIs(v, ziel.return_value)
                self.assertEqual(v["hoechstens"], hoechstens, (chain, gebuehr))
            self.assertEqual(ziel.call_args.args, ("an", 2.0) if chain == "DOI" else (chain, "an", 2.0))
        with self.assertRaises(ValueError):
            self.wm.versand_vorbereiten("BTC", "an", 2.0)
        self.wm.eth = None
        with self.assertRaises(RuntimeError):
            self.wm.versand_vorbereiten("ETH", "an", 2.0)

    def test_empfaenger_gesperrt_verteilt(self):
        for modul, chains in ((wallet_manager.doi_wallet, ("DOI",)),
                              (wallet_manager.tron_wallet, ("TRX", "USDT")),
                              (wallet_manager.eth_wallet, ("ETH", "wDOI"))):
            with mock.patch.object(modul, "empfaenger_gesperrt", lambda a: f"{a} gesperrt", create=True):
                for chain in chains:
                    self.assertEqual(wallet_manager.empfaenger_gesperrt(chain, "x"), "x gesperrt")
        self.assertIsNone(wallet_manager.empfaenger_gesperrt("BTC", "x"))


class TestKonfiguration(ImOrdner):
    def setUp(self):
        super().setUp()
        self.pfad = self.ordner / "config" / "config.yaml"
        self.pfad.parent.mkdir()

    def test_fund_2_vorlage_wird_gelesen(self):
        vorlage = (WURZEL / "config" / "config.example.yaml").read_bytes()
        self.assertFalse(vorlage.startswith(b"\xef\xbb\xbf"))
        for inhalt in (vorlage, b"\xef\xbb\xbf" + vorlage):
            self.pfad.write_bytes(inhalt)
            cfg = konfig.load_config(str(self.pfad))
            self.assertEqual(cfg["safety"], {"daily_limit_eur": 5.0, "undo_seconds": 10})
            self.assertEqual(cfg["xt_com"]["symbol"], "doi_usdt")
            self.assertTrue(list(cfg)[0].isascii())

    def test_alte_dateien(self):
        self.assertEqual(konfig.lese_datei(self.pfad), {})
        self.pfad.write_bytes(b"")
        self.assertEqual(konfig.lese_datei(self.pfad), {})
        self.pfad.write_bytes("# Schlüssel für Börse\nsafety:\ntron:\n  api_key: abc\n".encode("cp1252"))
        self.assertEqual(konfig.lese_datei(self.pfad), {"safety": {}, "tron": {"api_key": "abc"}})
        self.pfad.write_text("xt_com:\n  api_secret: " + GEHEIM)
        self.assertEqual(konfig.lese_datei(self.pfad)["xt_com"]["api_secret"], GEHEIM)
        self.assertTrue(konfig.geheimnis_lesbar(self.pfad))

    def test_fund_2_unlesbare_datei_bleibt_stehen(self):
        for inhalt in (f"safety:\n  max: 1\n xt_com: {GEHEIM}: x\n", "- liste\n", "nur text",
                       "safety: 5\n", "a: [" + GEHEIM, "\x00"):
            self.pfad.write_text(inhalt)
            with self.assertRaises(konfig.KonfigFehler) as gefangen:
                konfig.lese_datei(self.pfad)
            self.assertNotIn(GEHEIM, str(gefangen.exception))
            with self.assertRaises(konfig.KonfigFehler):
                konfig.schreibe_datei(self.pfad, {"general": {"theme": "dark"}})
            self.assertEqual(self.pfad.read_text(), inhalt)
            self.assertFalse(konfig.geheimnis_lesbar(self.pfad))

    def test_schreiben_erhaelt_den_rest(self):
        self.pfad.write_text("eigenes: [1, 2]\nsafety:\n  daily_limit_eur: 50\n")
        konfig.schreibe_datei(self.pfad, {"general": {"name": "Börse"}, "_hinweise": ["x"]})
        self.assertEqual(yaml.safe_load(self.pfad.read_text(encoding="utf-8")), {
            "eigenes": [1, 2], "safety": {"daily_limit_eur": 50}, "general": {"name": "Börse"}})
        vorher = self.pfad.read_bytes()
        with mock.patch.object(konfig.os, "fsync", side_effect=OSError(28, "voll")), \
                self.assertRaises(konfig.KonfigFehler):
            konfig.schreibe_datei(self.pfad, {"general": {}})
        self.assertEqual(self.pfad.read_bytes(), vorher)
        self.assertEqual([p.name for p in self.pfad.parent.iterdir()], ["config.yaml"])

    @unittest.skipUnless(os.name == "nt", "DPAPI gibt es nur unter Windows")
    def test_fund_4_secret_liegt_verschluesselt(self):
        konfig.schreibe_datei(self.pfad, {"xt_com": {"api_key": "k", "api_secret": GEHEIM}})
        roh = yaml.safe_load(self.pfad.read_text(encoding="utf-8"))["xt_com"]
        self.assertTrue(roh["api_secret"].startswith("dpapi:"))
        self.assertNotIn(GEHEIM, self.pfad.read_text(encoding="utf-8"))
        self.assertFalse(konfig.geheimnis_lesbar(self.pfad))
        self.assertEqual(konfig.load_config(str(self.pfad))["xt_com"]["api_secret"], GEHEIM)
        # Andere Abschnitte speichern laesst das Secret stehen, "" loescht es
        konfig.schreibe_datei(self.pfad, {"safety": {"daily_limit_eur": 1}})
        self.assertEqual(konfig.lese_datei(self.pfad)["xt_com"]["api_secret"], GEHEIM)
        konfig.schreibe_datei(self.pfad, {"xt_com": {"api_key": "k", "api_secret": ""}})
        self.assertEqual(konfig.lese_datei(self.pfad)["xt_com"]["api_secret"], "")
        # Klartext aus 0.9.14 nachtraeglich verschluesseln
        self.pfad.write_text("xt_com:\n  api_secret: " + GEHEIM)
        konfig.schreibe_datei(self.pfad, {})
        self.assertFalse(konfig.geheimnis_lesbar(self.pfad))
        self.assertEqual(konfig.lese_datei(self.pfad)["xt_com"]["api_secret"], GEHEIM)

    def test_fund_4_fremdes_secret_geht_nicht_verloren(self):
        for fremd in ("dpapi:AQAAANCMnd8BFdERjHoAwE", "dpapi:AQAA", "dpapi:kein base64!", "dpapi:"):
            self.pfad.write_text(yaml.safe_dump({"xt_com": {"api_key": "k", "api_secret": fremd}}))
            cfg = konfig.lese_datei(self.pfad)
            self.assertEqual(cfg["xt_com"]["api_secret"], "")
            self.assertEqual(len(cfg["_hinweise"]), 1)
            cfg["safety"] = {"daily_limit_eur": 1}
            konfig.schreibe_datei(self.pfad, cfg)
            roh = yaml.safe_load(self.pfad.read_text(encoding="utf-8"))
            self.assertEqual(roh, {"xt_com": {"api_key": "k", "api_secret": fremd},
                                   "safety": {"daily_limit_eur": 1}})
        cfg["xt_com"]["api_secret"] = "neu-neu-neu"
        konfig.schreibe_datei(self.pfad, cfg)
        self.assertNotIn("_hinweise", konfig.lese_datei(self.pfad))


def antwort(daten=None, status=200, text=None):
    r = requests.Response()
    r.status_code, r.url = status, "https://sapi.xt.com/"
    r._content = (json.dumps(daten) if text is None else text).encode()
    return r


class Boerse:
    """Nachbildung von XT.com: merkt sich Orders, prueft Signatur und Parameter."""

    def __init__(self, orders=()):
        self.offen, self.verlauf, self.posts = list(orders), [], []
        self.nach_post = None  # was der Aufrufer nach angenommener Order sieht
        self.storniert = True

    def _signatur(self, methode, pfad, headers, query="", body=""):
        kopf = {k: v for k, v in headers.items() if k != "validate-signature"}
        text = "&".join(f"{k}={v}" for k, v in sorted(kopf.items())) + f"#{methode}#{pfad}"
        text += (f"#{query}" if query else "") + (f"#{body}" if body else "")
        assert headers["validate-signature"] == hmac.new(
            b"geheim", text.encode(), hashlib.sha256).hexdigest(), "Signatur falsch"

    def request(self, methode, url, data="", headers=None, **_):
        pfad, _, query = url.removeprefix("https://sapi.xt.com").partition("?")
        self._signatur(methode, pfad, headers, query, data)
        return pfad, data

    def post(self, url, **kw):
        pfad, body = self.request("POST", url, **kw)
        assert pfad == "/v4/order"
        order = json.loads(body)
        self.posts.append(order)
        self.offen.append({"orderId": len(self.posts), "clientOrderId": order.get("clientOrderId"),
                           "side": order["side"], "price": order.get("price"), "avgPrice": None,
                           "origQty": order.get("quantity"), "executedQty": "", "state": "NEW"})
        if self.nach_post is None:
            return antwort({"rc": 0, "result": {"orderId": len(self.posts)}})
        if isinstance(self.nach_post, Exception):
            raise self.nach_post
        return self.nach_post

    def get(self, url, **kw):
        pfad, _ = self.request("GET", url, **kw)
        return antwort({"rc": 0, "result": self.offen if pfad == "/v4/open-order" else {
            "hasPrev": False, "hasNext": False, "items": self.verlauf}})

    def delete(self, url, **kw):
        pfad, body = self.request("DELETE", url, **kw)
        if pfad == "/v4/open-order":
            if not body or json.loads(body) != {"bizType": "SPOT", "symbol": "doi_usdt"}:
                return antwort({"rc": 1, "mc": "INVALID_PARAMS"})
            if self.storniert:
                self.offen.clear()
        return antwort({"rc": 0})


class TestBoerse(unittest.TestCase):
    def setUp(self):
        self.xt = xt_client.XTClient("schluessel", "geheim")
        self.xt.session = self.boerse = Boerse()
        schlaf = mock.patch.object(xt_client.time, "sleep")
        schlaf.start()
        self.addCleanup(schlaf.stop)

    def test_fund_47_ohne_antwort_ist_die_order_unklar(self):
        for stoerung in (requests.exceptions.ReadTimeout("zu lang"),
                         requests.exceptions.ConnectionError("abgerissen"),
                         requests.exceptions.ChunkedEncodingError("halb"),
                         antwort({}, 502), antwort({}, 504), antwort(text="<html>"),
                         antwort(text="[]"), antwort({})):
            self.boerse.nach_post = stoerung
            with self.assertRaisesRegex(ConnectionError, "kann trotzdem bestehen"):
                self.xt.place_limit_order("BUY", "0.02", 100)
            kennung = self.xt.neue_kennung()
            with self.assertRaises(xt_client.OrderUnklar) as gefangen:
                self.xt.place_limit_order("BUY", "0.02", 100, client_order_id=kennung)
            self.assertEqual(gefangen.exception.client_order_id, kennung)
            self.assertIsInstance(gefangen.exception, ConnectionError)
            self.assertEqual(self.xt.suche_order(kennung)["order_id"], str(len(self.boerse.posts)))
        # Ausgefuehrt: nicht mehr offen, nur noch im Verlauf
        self.boerse.verlauf, self.boerse.offen = self.boerse.offen, []
        self.assertEqual(self.xt.suche_order(kennung)["client_order_id"], kennung)
        self.assertIsNone(self.xt.suche_order(self.xt.neue_kennung()))

    def test_sichere_fehler_sind_nicht_unklar(self):
        keine_verbindung = requests.exceptions.ConnectionError(mock.Mock(
            reason=xt_client.NewConnectionError(None, "kein Netz")))
        for stoerung in (requests.exceptions.ConnectTimeout("kein Netz"), keine_verbindung,
                         antwort({}, 401)):
            self.boerse.nach_post = stoerung
            with self.assertRaises(ConnectionError) as gefangen:
                self.xt.place_market_order("SELL", 5)
            self.assertNotIsInstance(gefangen.exception, xt_client.OrderUnklar)
        self.boerse.nach_post = antwort({"rc": 1, "mc": "ORDER_003"})
        with self.assertRaisesRegex(ValueError, "ORDER_003"):
            self.xt.place_market_order("SELL", 5)

    def test_kennung_je_order(self):
        kennungen = {self.xt.neue_kennung() for _ in range(50)}
        self.assertEqual(len(kennungen), 50)
        for k in kennungen:
            self.assertRegex(k, r"\A[A-Za-z0-9]{4,22}\Z")
        erste = self.xt.place_limit_order("BUY", "0.02", 100)
        zweite = self.xt.place_market_order("BUY", quote_quantity=5)
        gesendet = [p["clientOrderId"] for p in self.boerse.posts]
        self.assertEqual(gesendet, [erste["client_order_id"], zweite["client_order_id"]])
        self.assertNotEqual(*gesendet)
        self.assertEqual(self.boerse.posts[1]["timeInForce"], "IOC")
        for falsch in ("abc", "x" * 23, "mit-Strich"):
            with self.assertRaises(ValueError):
                self.xt.place_limit_order("BUY", "0.02", 100, client_order_id=falsch)
        self.assertEqual(len(self.boerse.posts), 2)

    def test_fund_50_alle_stornieren(self):
        self.boerse.offen = [{"orderId": 1}, {"orderId": 2}]
        self.assertEqual(self.xt.cancel_all_orders()["status"], "ALL_CANCELED")
        self.assertEqual(self.boerse.offen, [])
        self.boerse.offen, self.boerse.storniert = [{"orderId": 3}], False
        with self.assertRaisesRegex(RuntimeError, "1 offene"):
            self.xt.cancel_all_orders()
        self.assertEqual(self.xt.cancel_order("3")["status"], "CANCELED")

    def test_fund_48_alter_des_kurses(self):
        jetzt = int(time.time())
        for t, stand, alt in ((jetzt * 1000, jetzt, False), ((jetzt - 90000) * 1000, jetzt - 90000, True),
                              (None, 0, True)):
            self.xt._public_get = mock.Mock(return_value={"rc": 0, "result": [{"s": "doi_usdt", "p": "0.018", "t": t}]})
            kurs = self.xt.get_ticker()
            self.assertEqual((kurs["stand"], kurs["veraltet"], kurs["price"]), (stand, alt, 0.018))

    def test_fund_48_handel_ruht(self):
        eintrag = {"symbol": "doi_usdt", "state": "ONLINE", "tradingEnabled": True}
        for symbole, erwartet in (([eintrag], True), ([], False), ([{**eintrag, "tradingEnabled": False}], False)):
            self.xt._public_get = mock.Mock(return_value={"rc": 0, "result": {"symbols": symbole}})
            self.assertIs(self.xt.ist_gelistet(), erwartet)
        for kaputt in ({"return_value": {"rc": 0, "result": None}}, {"side_effect": ConnectionError("weg")}):
            self.xt._public_get = mock.Mock(**kaputt)
            self.assertIsNone(self.xt.ist_gelistet())


class TestExport(unittest.TestCase):
    @staticmethod
    def _tx(**mehr):
        return {"hash": "ab", "direction": "received", "value": 5.0, "symbol": "USDT",
                "timestamp": 1767350000, "from": "a", "to": "b", "block": 1, **mehr}

    def test_fund_51_buchungen_derselben_transaktion(self):
        for symbol in ("USDT", "wDOI"):
            paar = [self._tx(symbol=symbol, log_index=0), self._tx(symbol=symbol, log_index=1, value=7.0)]
            self.assertEqual(len(tx_export.build_rows("W", symbol, paar + paar)), 2)
            # Ohne log_index lieber eine Zeile zu viel als eine zu wenig
            ohne = [self._tx(symbol=symbol), self._tx(symbol=symbol, value=7.0)]
            self.assertEqual(len(tx_export.build_rows("W", symbol, ohne)), 2)
        for symbol in ("DOI", "TRX", "ETH"):
            eins = self._tx(symbol=symbol)
            self.assertEqual(len(tx_export.build_rows("W", symbol, [eins, dict(eins), {**eins, "note": "gas"}])), 2)

    def test_fehlschlag_zaehlt_nicht(self):
        tx = self._tx(direction="sent", fehlschlag="Fehlgeschlagen, nichts übertragen")
        zeile, = tx_export.build_rows("W", "USDT", [tx], {"ab": "Miete"})
        self.assertEqual(zeile["Notiz"], "Fehlgeschlagen, nichts übertragen (Miete)")
        self.assertEqual(str(zeile["Betrag"]), "0.0")
        self.assertEqual(tx_export.tx_to_row(tx, "W")["Notiz"], "Fehlgeschlagen, nichts übertragen")
        # Die Gebuehr einer gescheiterten Sendung ist trotzdem bezahlt
        gebuehr = tx_export.tx_to_row({**tx, "symbol": "ETH", "value": 0.002, "note": "Netzwerkgebühr"}, "W")
        self.assertEqual(gebuehr["Betrag_signiert"], -0.002)

    def test_gleiche_namen_ueberschreiben_sich_nicht(self):
        vergeben, lang = set(), "x" * 70
        namen = [tx_export.eindeutiger_name(n, vergeben) for n in ("A", "a", "A/B", "A_B", "A", lang, lang)]
        self.assertEqual(namen[:5], ["A", "a (2)", "A/B", "A_B (2)", "A (3)"])
        self.assertEqual(len({tx_export.export_filename(n, "DOI", "csv").lower() for n in namen}), 7)


class TestKonsole(ImOrdner):
    def _lauf(self, funktion, *args, eingaben=()):
        aus = io.StringIO()
        with mock.patch("builtins.input", side_effect=list(eingaben)), contextlib.redirect_stdout(aus), \
                mock.patch.object(wallet_app.getpass, "getpass", return_value="passwort-zwei"), \
                mock.patch.object(wallet_app, "_auto_connect_doi", create=True), \
                mock.patch.object(wallet_app, "load_tron_api_key", return_value=""):
            ergebnis = funktion(*args)
        return ergebnis, aus.getvalue()

    def test_fund_3_tippfehler_bei_load(self):
        ergebnis, text = self._lauf(wallet_app.startup, "walet.dat", eingaben=["0"])
        self.assertIsNone(ergebnis)
        self.assertIn("nicht gefunden: walet.dat", text)
        self.assertNotIn("Neues Wallet erstellen", text)

    def test_fund_3_neues_wallet_neben_dem_alten(self):
        self._wallet()
        vorher = Path("wallet.dat").read_bytes()
        # Eingetippter belegter Name: erneute Frage, dann der freie Vorschlag
        wm, _ = self._lauf(wallet_app.startup, eingaben=["1", "", "wallet.dat", ""])
        self.assertEqual(Path(wm.wallet_path).name, "wallet-2.dat")
        wm, _ = self._lauf(wallet_app.startup, eingaben=["2", WORTE, ""])
        self.assertEqual(Path(wm.wallet_path).name, "wallet-3.dat")
        self.assertEqual(Path("wallet.dat").read_bytes(), vorher)

    def test_fund_2_konsole_meldet_unlesbare_datei(self):
        wallet_app.load_config_data.cache_clear()
        self.addCleanup(wallet_app.load_config_data.cache_clear)
        for stoerung, erwartet in ((konfig.KonfigFehler("config.yaml ist nicht lesbar"), "nicht lesbar"),
                                   (FileNotFoundError("fehlt"), "")):
            wallet_app.load_config_data.cache_clear()
            with mock.patch.object(wallet_app, "load_config", side_effect=stoerung):
                config, text = self._lauf(wallet_app.load_config_data)
            self.assertEqual(config, {})
            self.assertIn(erwartet, text)

    def test_gebuehr_vor_der_bestaetigung(self):
        angaben = {"gebuehr": 0.5, "waehrung": "TRX", "geschaetzt": True, "hoch": True,
                   "hoechstens": 1.5, "hinweise": ["Hinweis X"]}
        wm = mock.Mock()
        wm.versand_vorbereiten.return_value = angaben
        wm.send.return_value = {"txID": "cd"}
        _, text = self._lauf(wallet_app._bestaetigen_und_senden, wm, "TRX", "an", 1.0, eingaben=["nein"])
        self.assertIn("0.50000000 TRX, höchstens 1.50000000", text)
        self.assertIn("Hinweis X", text)
        wm.send.assert_not_called()
        _, text = self._lauf(wallet_app._bestaetigen_und_senden, wm, "TRX", "an", 1.0, eingaben=["ja"])
        wm.send.assert_called_once_with("TRX", "an", 1.0, max_gebuehr=1.5)
        self.assertIn("TX-ID: cd", text)
        wm.send.side_effect = fehler.VersandUnklar("cd", "TRX", "weg")
        _, text = self._lauf(wallet_app._bestaetigen_und_senden, wm, "TRX", "an", 1.0, eingaben=["ja"])
        self.assertNotIn("✅", text)
        self.assertNotIn("❌", text)
        self.assertIn("cd", text)

    def test_order_in_der_konsole(self):
        xt = mock.Mock(has_credentials=True)
        xt.get_ticker.return_value = {"price": 0.018, "stand": 1795082359, "veraltet": True}
        xt.ist_gelistet.return_value = False
        _, text = self._lauf(wallet_app.place_order, xt)
        self.assertIn("veraltet", text)
        self.assertIn("19.11.2026", text)
        self.assertIn("nicht an", text)
        xt.ist_gelistet.return_value = None
        xt.place_limit_order.side_effect = xt_client.OrderUnklar("ix12", "weg")
        xt.suche_order.return_value = {"order_id": "77", "status": "NEW"}
        _, text = self._lauf(wallet_app.place_order, xt, eingaben=["v", "limit", "0.02", "5", "ja"])
        xt.suche_order.assert_called_once_with("ix12")
        self.assertIn("Nr. 77", text)
        self.assertNotIn("❌", text)

    def test_unklare_eingabe_ist_kein_verkauf(self):
        xt = mock.Mock(has_credentials=True)
        xt.get_ticker.return_value = {"price": 0.02, "stand": time.time(), "veraltet": False}
        xt.place_limit_order.return_value = {"order_id": "1"}
        for eingabe, seite in (("", None), ("kau", None), ("j", None), ("Kauf", "BUY"), ("verkaufen", "SELL")):
            xt.place_limit_order.reset_mock()
            _, text = self._lauf(wallet_app.place_order, xt, eingaben=[eingabe, "limit", "0.02", "5", "ja"])
            if seite:
                self.assertEqual(xt.place_limit_order.call_args.args[0], seite)
            else:
                xt.place_limit_order.assert_not_called()
                self.assertIn("k oder v", text)

    def test_saldo_nicht_abrufbar_beendet_die_konsole_nicht(self):
        wm = mock.Mock()
        wm.tron.get_trx_balance.side_effect = ConnectionError("weg")
        for senden in (wallet_app.send_trx, wallet_app.send_usdt):
            _, text = self._lauf(senden, wm, eingaben=["TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", "1"])
            self.assertIn("nichts gesendet", text)
        wm.send.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
