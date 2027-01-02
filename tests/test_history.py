# Regressionstests: Transaktionsliste, Wiederverbindung, Sendestatus (29.12.2026).
#
# Befund: Die Liste wurde erst gezeichnet, wenn alle Waehrungen geladen waren.
# Die wDOI-Abfrage lief nach einer Abweisung durch Blockscout minutenlang ins
# Leere, bis dahin fehlten auch DOI, TRX und USDT.
#
# Alle Tests laufen offline und ohne Fenster.
# Ausfuehren:  python -m unittest tests.test_history -v

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wallet_gui
from src.wallet.crypto_utils import address_to_script_pubkey, hash256
from src.wallet.doi_wallet import DoiWallet
from src.wallet.eth_wallet import EthWallet
from src.wallet.wallet_manager import WalletManager
from wallet_gui import WalletApp

TEST_MNEMONIC = ("abandon " * 11 + "about").strip()
ME = "0x00000000000000000000000000000000000000Aa"
OTHER = "0x00000000000000000000000000000000000000bb"


def _response(result, status="1"):
    return mock.Mock(raise_for_status=lambda: None,
                     json=lambda: {"status": status, "message": "OK", "result": result})


def _eth_row(**kw):
    row = {"hash": "0x1", "from": ME.lower(), "to": OTHER, "value": "0", "gasUsed": "21000",
           "gasPrice": "1000000000", "timeStamp": "1700000000", "blockNumber": "5", "isError": "0"}
    return {**row, **kw}


class TestEthHistory(unittest.TestCase):
    def setUp(self):
        self.eth = EthWallet()
        self.eth._address = ME

    def _get(self, *pages):
        return mock.patch("requests.get", side_effect=list(pages))

    def test_empty_history_needs_one_request(self):
        with self._get(_response([])) as get:
            self.assertEqual(self.eth.get_wdoi_history(limit=200), [])
        self.assertEqual(get.call_count, 1)

    def test_error_is_not_reported_as_empty(self):
        with self._get(_response("Max rate limit reached", status="0")):
            with self.assertRaises(ConnectionError):
                self.eth.get_wdoi_history(limit=200)

    def test_wdoi_fields(self):
        row = _eth_row(**{"from": OTHER, "to": ME.lower(), "value": str(25 * 10 ** 17)})
        with self._get(_response([row])):
            tx = self.eth.get_wdoi_history(limit=200)[0]
        self.assertEqual((tx["hash"], tx["direction"], tx["value"], tx["block"]),
                         ("0x1", "received", 2.5, 5))

    def test_export_loads_all_pages(self):
        with mock.patch.object(EthWallet, "HISTORY_PAGE_SIZE", 2):
            rows = [_eth_row(hash=f"0x{i}") for i in range(3)]
            with self._get(_response(rows[:2]), _response(rows[2:])):
                self.assertEqual(len(self.eth.get_wdoi_history(limit=None)), 3)

    def test_eth_fee_and_failed_transaction(self):
        rows = [_eth_row(hash="0xa"),
                _eth_row(hash="0xb", value=str(10 ** 18), isError="1"),
                _eth_row(hash="0xc", value=str(10 ** 18)),
                _eth_row(hash="0xd", **{"from": OTHER, "to": ME})]
        with self._get(_response(rows)):
            txs = {t["hash"]: t for t in self.eth.get_eth_history(limit=200)}
        self.assertEqual(txs["0xa"]["note"], "Netzwerkgebühr")
        self.assertAlmostEqual(txs["0xb"]["value"], 0.000021)   # nur Gebuehr
        self.assertAlmostEqual(txs["0xc"]["value"], 1.000021)
        self.assertNotIn("0xd", txs)                            # fremde Gebuehr


class TestFetchHistory(unittest.TestCase):
    def _app(self):
        app = SimpleNamespace(HISTORY_DISPLAY_LIMIT=200, _block_heights={},
                              _enrich_doi_history=lambda wm, raw, max_txs: [
                                  {"hash": r["tx_hash"]} for r in raw])
        return app

    def test_doi_is_available_before_slow_chains_and_errors_stay_local(self):
        order = []

        def _fail(limit):
            order.append("wdoi-start")
            raise ConnectionError("403")

        wm = SimpleNamespace(
            doi=SimpleNamespace(get_history=lambda: [{"tx_hash": "d1", "height": 1}],
                                last_history_complete=True,
                                electrum=SimpleNamespace(get_tip=lambda: {"height": 9})),
            tron=SimpleNamespace(get_history=lambda limit: [], get_usdt_history=lambda limit: []),
            eth=SimpleNamespace(get_wdoi_history=_fail, get_eth_history=lambda limit: []))
        app = self._app()
        data = WalletApp._fetch_history_data(
            app, wm, chain_cb=lambda chain, partial: order.append(chain))
        self.assertEqual(order, ["doi", "trx", "usdt", "wdoi-start", "eth"])
        self.assertEqual(data["doi"], [{"hash": "d1"}])
        self.assertEqual(data["_incomplete"], ["wDOI"])
        self.assertNotIn("wdoi", data)
        self.assertEqual(app._block_heights["doi"], 9)

    def _load(self, fetch, old):
        """Fuehrt _load_history synchron aus, gibt App und Slot zurueck."""
        wm = object()
        slot = {"wm": wm, "hist_data": old}
        app = SimpleNamespace(
            _wallet_slots=[slot], _active_slot=0, _hist_gen=1, _hist_loading=True,
            _hist_data=old, _fetch_history_data=fetch, status="", rendered=[],
            _safe_after=lambda ms, cb: cb())
        app._update_hist_status = lambda text: setattr(app, "status", text)
        app._render_history = lambda keep_scroll: app.rendered.append(dict(app._hist_data))
        WalletApp._load_history(app, 0, 1)
        return app, slot

    def test_failed_chain_keeps_previous_entries(self):
        old = {"doi": [{"hash": "d1"}], "usdt": [{"transaction_id": "u1"}], "_incomplete": []}
        app, slot = self._load(
            lambda wm, **kw: {"doi": [{"hash": "d2"}], "_incomplete": ["DOI", "USDT"]}, old)
        self.assertEqual(slot["hist_data"]["doi"], [{"hash": "d2"}, {"hash": "d1"}])
        self.assertEqual(slot["hist_data"]["usdt"], [{"transaction_id": "u1"}])
        self.assertIn("DOI, USDT", app.status)
        self.assertFalse(app._hist_loading)

    def test_unexpected_error_does_not_block_later_refreshes(self):
        def _boom(wm, **kw):
            raise KeyError("unerwartet")
        with self.assertLogs("wallet_gui", "ERROR"):
            app, _ = self._load(_boom, {})
        self.assertFalse(app._hist_loading)
        self.assertIn("unvollständig", app.status)

    def test_empty_text_distinguishes_states(self):
        app = SimpleNamespace(_hist_loading=True, wm=object(), _hist_data={})
        text = lambda: WalletApp._empty_history_text(app)
        self.assertIn("werden geladen", text())
        app._hist_loading = False
        self.assertEqual(text(), "Noch keine Transaktionen")
        app._hist_data = {"_incomplete": ["DOI"]}
        self.assertIn("nicht vollständig", text())


class TestTronNormalize(unittest.TestCase):
    def test_small_usdt_amount(self):
        app = SimpleNamespace(wm=SimpleNamespace(tron=SimpleNamespace(primary_address="Tme")))
        tx = {"transaction_id": "t", "block_timestamp": 1798417062000, "from": "Tx", "to": "Tme",
              "token_info": {"decimals": 6}, "value": "50000"}
        n = WalletApp._normalize_tx(app, tx, "usdt")
        self.assertEqual(n["value"], 0.05)       # vorher 50000
        self.assertEqual(n["direction"], "received")
        self.assertTrue(n["confirmed"])          # vorher "Unbestaetigt"


# Vorgaenger-Transaktion: 10 DOI auf die erste Empfangsadresse des Testwallets
def _vorgaenger(addr):
    script = address_to_script_pubkey(addr)
    return (b"\x01\0\0\0\x01" + b"\x11" * 32 + b"\0" * 5 + b"\xff" * 4 + b"\x01"
            + (10 ** 9).to_bytes(8, "little") + bytes([len(script)]) + script + b"\0" * 4)


class _Electrum:
    def __init__(self, connected=True, online=True):
        self.is_connected, self.online, self.error = connected, online, None

    def connect(self):
        self.is_connected = self.online
        return self.online

    def get_history(self, addr):
        return []

    def get_balance(self, addr):
        return {"confirmed": 10 ** 9, "unconfirmed": 0}

    def get_utxos(self, addr):
        self.roh = _vorgaenger(addr)
        return [{"tx_hash": hash256(self.roh)[::-1].hex(), "tx_pos": 0, "value": 10 ** 9, "height": 1}]

    def get_raw_transactions(self, hashes):
        return [self.roh.hex() for _ in hashes]

    def broadcast_transaction(self, raw):
        if self.error:
            raise self.error
        return "cd" * 32


class TestDoiConnection(unittest.TestCase):
    def setUp(self):
        self.doi = DoiWallet()
        self.doi.restore(TEST_MNEMONIC)
        self.to = self.doi.seed_manager.get_receive_address(4)
        only = self.doi.seed_manager.get_receive_address(0)
        self.doi._watch = {only}

    def test_reconnects_after_connection_loss(self):
        self.doi.electrum = _Electrum(connected=False)
        self.doi._discovered = True
        self.assertEqual(self.doi.get_history(), [])
        self.assertTrue(self.doi.electrum.is_connected)

    def test_missed_discovery_runs_after_reconnect(self):
        self.doi.electrum = _Electrum(connected=False)
        with mock.patch.object(self.doi, "discover_addresses") as disc:
            self.doi.get_history()
        disc.assert_called_once()

    def test_offline_raises(self):
        self.doi.electrum = _Electrum(connected=False, online=False)
        with self.assertRaises(ConnectionError):
            self.doi.get_history()

    def test_aborted_discovery_keeps_known_range(self):
        self.doi.electrum = _Electrum()
        self.doi._max_used = {0: 59, 1: 3}
        self.doi._deep_scan_pending = True
        with mock.patch.object(self.doi, "_query_history_with_retry",
                               side_effect=ConnectionError("weg")):
            self.doi.discover_addresses()
        self.assertEqual(self.doi._max_used, {0: 59, 1: 3})
        self.assertTrue(self.doi._deep_scan_pending)
        self.assertFalse(self.doi._discovered)

    def _send(self, error):
        self.doi.electrum = _Electrum()
        self.doi.electrum.error = error
        wm = SimpleNamespace(doi=self.doi, save_state=lambda: None)
        return WalletManager.send(wm, "DOI", self.to, 1.0)

    def test_rejected_broadcast_raises(self):
        with self.assertRaisesRegex(RuntimeError, "Broadcast fehlgeschlagen"):
            self._send(RuntimeError("bad-txns-inputs-missingorspent"))

    def test_already_known_transaction_counts_as_sent(self):
        result = self._send(RuntimeError("txn-already-in-mempool"))
        self.assertEqual(result["status"], "broadcast")
        self.assertEqual(len(result["txid"]), 64)

    def test_connection_loss_while_sending_warns_against_resending(self):
        with self.assertRaisesRegex(ConnectionError, "nicht erneut senden"):
            self._send(ConnectionError("weg"))


class TestFiles(unittest.TestCase):
    def test_new_wallet_never_overwrites(self):
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                self.assertEqual(wallet_gui.free_wallet_path("wallet-1.dat"), "wallet-1.dat")
                Path("wallet-1.dat").write_text("x")
                Path("wallet-2.dat.state.json").write_text("{}")
                self.assertEqual(
                    wallet_gui.free_wallet_path("wallet-1.dat", ["wallet-3.dat", None]),
                    "wallet-4.dat")
            finally:
                os.chdir(cwd)

    def test_config_lies_next_to_exe(self):
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable", os.path.join("X", "Wallet.exe")):
            self.assertEqual(wallet_gui._config_path(), Path("X/config/config.yaml"))


if __name__ == "__main__":
    unittest.main()
