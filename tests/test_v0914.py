# Regressionstests fuer v0.9.14: veraltete wDOI- und ETH-Liste (02.01.2027). Offline.
#
# Befund: Eine bestaetigte wDOI-Sendung fehlte in der Liste. Der Zwischenspeicher
# vor Routescan beantwortete dieselbe Anfrage mit einer Liste von vor der Sendung.
# Ausfuehren:  python -m unittest tests.test_v0914 -v

import socket
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from web3.exceptions import TransactionNotFound

from src.wallet.eth_wallet import EthWallet
from tests.test_history import ME, OTHER, _eth_row, _response
from wallet_gui import WalletApp

H = "0x" + "ab" * 32


class _Speicher:
    """Zwischenspeicher wie vor Routescan: gleiche Anfrage, gleiche alte Antwort."""

    def __init__(self):
        self.zeilen, self.alt = [], {}

    def get(self, url, params, **kw):
        return self.alt.setdefault(tuple(params.items()), _response(list(self.zeilen)))


class TestVeralteteListe(unittest.TestCase):
    def setUp(self):
        self.eth = EthWallet()
        self.eth._address = ME

    def test_neue_buchung_erscheint_trotz_zwischenspeicher(self):
        dienst = _Speicher()
        with mock.patch("requests.get", dienst.get):
            for laden in (self.eth.get_wdoi_history, self.eth.get_eth_history):
                for limit in (200, None):
                    with self.subTest(laden.__name__, limit=limit):
                        dienst.zeilen = []
                        self.assertEqual(laden(limit=limit), [])
                        dienst.zeilen = [_eth_row(value="5")]
                        self.assertEqual(len(laden(limit=limit)), 1)


class TestEigeneSendung(unittest.TestCase):
    nummer = 5  # naechste Nummer laut Knoten

    def setUp(self):
        self.eth = EthWallet()
        self.eth._address = ME
        self.eth._versand_merken("wDOI", H, OTHER, 10.0, 5)
        self.eth._rpc_url = "http://knoten.test"

    def _laden(self, zeilen=(), beleg=None, laden="get_wdoi_history", **kw):
        abruf = mock.Mock(side_effect=TransactionNotFound("")) if beleg is None else mock.Mock(return_value=beleg)
        self.eth._pruef_knoten = lambda: SimpleNamespace(eth=SimpleNamespace(
            get_transaction_receipt=abruf, get_transaction_count=lambda adresse, stand: self.nummer))
        with mock.patch("requests.get", return_value=_response(list(zeilen))):
            return getattr(self.eth, laden)(limit=200, **kw), abruf

    def test_wartend_dann_bestaetigt_dann_vom_dienst(self):
        (tx,), _ = self._laden()
        self.assertEqual((tx["hash"], tx["value"], tx["direction"], tx["block"]), (H, 10.0, "sent", 0))
        (tx,), _ = self._laden(beleg={"status": 1, "blockNumber": 77})
        self.assertEqual(tx["block"], 77)
        txs, abruf = self._laden([_eth_row(hash=H, value=str(10 ** 19), blockNumber="77")])
        self.assertEqual([(t["hash"], t["timestamp"]) for t in txs], [(H, 1700000000)])
        abruf.assert_not_called()

    def test_fehlgeschlagene_sendung_bleibt_mit_hinweis(self):
        for beleg in ({"status": 0, "blockNumber": 77}, None):
            (tx,), _ = self._laden(beleg=beleg)
            self.assertEqual((tx["fehlschlag"], tx["value"]), ("Fehlgeschlagen, nichts übertragen", 10.0))

    def test_nur_eigene_waehrung_und_adresse(self):
        self.assertEqual(self._laden(laden="get_eth_history")[0], [])
        self.assertEqual(self._laden(address=OTHER)[0], [])

    def test_ersetzte_sendung_erst_nach_wartezeit(self):
        self.nummer = 6
        self.assertNotIn("fehlschlag", self._laden()[0][0])
        self.eth._versendet[0]["timestamp"] -= 301
        self.nummer = 5
        self.assertNotIn("fehlschlag", self._laden()[0][0])  # wartet nur lange
        self.nummer = 6
        self.assertEqual(self._laden()[0][0]["fehlschlag"], "Ersetzt, nichts übertragen")

    def test_stummer_knoten_haelt_die_liste_nicht_auf(self):
        self.eth._versand_merken("wDOI", "0x" + "cd" * 32, OTHER, 1.0, 6)
        with socket.socket() as stumm:
            stumm.bind(("127.0.0.1", 0))
            stumm.listen()
            self.eth._rpc_url = f"http://127.0.0.1:{stumm.getsockname()[1]}"
            start = time.time()
            with mock.patch("requests.get", return_value=_response([_eth_row()])):
                self.assertEqual(len(self.eth.get_wdoi_history(limit=200)), 3)
            self.assertLess(time.time() - start, 7)  # eine Frist von 4 s fuer beide

    def test_knoten_nicht_verbunden(self):
        self.eth._rpc_url = None
        with mock.patch("requests.get", return_value=_response([])):
            self.assertEqual(self.eth.get_wdoi_history(limit=200)[0]["block"], 0)

    def _app(self, daten):
        app = SimpleNamespace(
            _hist_loading=False, _hist_gen=0, _active_slot=0, _hist_data=daten, gezeigt=[],
            _wallet_slots=[{"wm": SimpleNamespace(eth=self.eth)}], _update_hist_status=lambda t: None,
            _load_history=lambda *a: None)
        app._render_history = lambda keep_scroll: app.gezeigt.append(app._hist_data)
        return app

    def test_liste_zeigt_sendung_vor_dem_laden(self):
        alt = [{"hash": "0x1"}]
        app = self._app({"wdoi": alt, "_incomplete": []})
        for _ in range(2):  # zweites Laden verdoppelt nichts
            WalletApp._refresh_history_async(app, force=True)
        self.assertEqual([t["hash"] for t in app.gezeigt[-1]["wdoi"]], [H, "0x1"])
        self.assertEqual(alt, [{"hash": "0x1"}])
        self.assertNotIn("eth", app.gezeigt[-1])

    def test_bestaetigungen_zaehlen_weiter(self):
        app = SimpleNamespace(HISTORY_DISPLAY_LIMIT=200, _block_heights={"doi": 0, "eth": 5}, _tx_notes={})
        wm = SimpleNamespace(doi=None, tron=None, eth=self.eth)
        self.eth._versendet.clear()
        with mock.patch("requests.get", return_value=_response([_eth_row(blockNumber="7", confirmations="41")])):
            daten = WalletApp._fetch_history_data(app, wm)
        self.assertIn("42 Bestätigungen", WalletApp._tx_beschreiben(app, daten["wdoi"][0])["status"])

    def test_wartende_stehen_oben(self):
        zeilen = []
        app = SimpleNamespace(
            _pages=["history"], _hist_filter=SimpleNamespace(get=lambda: "Alle"), _block_heights={}, _tx_notes={},
            _hist_data={"wdoi": [{"hash": h, "symbol": "wDOI", "direction": "sent", "timestamp": t, "block": b}
                                 for h, t, b in (("neu", 300, 9), ("wartet", 100, 0), ("alt", 50, 8))]},
            _normalize_tx=lambda tx, chain: tx, _empty_history_text=lambda: "",
            _hist_liste=SimpleNamespace(setzen=lambda z, *a, **k: zeilen.extend(z)))
        app._tx_beschreiben = lambda tx: WalletApp._tx_beschreiben(app, tx)
        WalletApp._render_history(app)
        self.assertEqual([z["hash"] for z in zeilen], ["wartet", "neu", "alt"])

    def test_ohne_wallet(self):
        app = self._app({})
        app._wallet_slots[0]["wm"] = None
        WalletApp._refresh_history_async(app)
        self.assertEqual(app.gezeigt, [{}])


if __name__ == "__main__":
    unittest.main()
