# Regressionstests fuer v0.9.15: Versand von ETH, wDOI, TRX und USDT (Funde 31 bis 37).
# Offline mit nachgebildeten Knoten und Wegwerf-Schluesseln, es wird nichts gesendet.
# Ausfuehren:  python -m unittest tests.test_v0915_evm -v

import hashlib
import json
import secrets
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests
import rlp
from eth_account import Account
from web3 import Web3

from src.wallet import eth_wallet, tron_network, tron_wallet
from src.wallet.eth_wallet import EthWallet
from src.wallet.tron_crypto import hex_to_tron_address, tron_address_to_hex
from src.wallet.tron_network import TronClient
from src.wallet.tron_wallet import TronWallet
from src.wallet.wallet_manager import WalletManager
from tests.test_history import ME, _eth_row, _response
from tests.test_senden import RAW_TRX, RAW_USDT, TRON_AN, TRON_USDT, TRON_VON

try:
    from src.wallet.fehler import VersandUnklar
except ImportError:  # alter Stand
    class VersandUnklar(Exception):
        pass

WDOI = "0xA2B6c1a7EFB3dFa75E2d9DF1180b02668c06da72"


# ── Ethereum ──────────────────────────────────

class _Knoten(BaseHTTPRequestHandler):
    """Ethereum-Knoten ueber HTTP. Sein Zustand steht am Server."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        k = self.server
        anfrage = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        methode, params = anfrage["method"], anfrage["params"]
        ergebnis = fehler = None
        if methode == "eth_sendRawTransaction":
            k.versuche.append(params[0])
            if params[0] in k.pool:
                fehler = {"code": -32000, "message": "already known"}
            elif k.ablehnen:
                fehler = k.ablehnen
            elif k.annehmen:
                k.pool.append(params[0])
            if k.verlieren:
                k.verlieren -= 1
                self.close_connection = True
                return
            if k.http_status != 200:
                self.send_response(k.http_status)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            ergebnis = Web3.to_hex(Web3.keccak(hexstr=params[0]))
        elif methode == "eth_getTransactionByHash":
            da = k.zeigen and params[0] in [Web3.to_hex(Web3.keccak(hexstr=r)) for r in k.pool]
            ergebnis = {"hash": params[0]} if da else None
        elif methode == "eth_getTransactionReceipt":
            ergebnis = k.belege.get(params[0])
        elif methode == "eth_estimateGas" and k.revert:
            fehler = {"code": 3, "message": "execution reverted", "data": "0x"}
        else:
            ergebnis = {
                "web3_clientVersion": "x", "eth_chainId": "0x1", "eth_blockNumber": "0x10",
                "eth_gasPrice": hex(k.gaspreis), "eth_getBalance": hex(10**18), "eth_getCode": k.code,
                "eth_getTransactionCount": hex(k.nonce), "eth_estimateGas": hex(50_000),
                "eth_call": "0x" + (10**24).to_bytes(32, "big").hex()}.get(methode)
        antwort = json.dumps({"jsonrpc": "2.0", "id": anfrage["id"],
                              **({"error": fehler} if fehler else {"result": ergebnis})}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(antwort)))
        self.end_headers()
        self.wfile.write(antwort)


class TestEthereum(unittest.TestCase):
    def setUp(self):
        self.k = ThreadingHTTPServer(("127.0.0.1", 0), _Knoten)
        self.k.daemon_threads = True
        self.k.__dict__.update(
            versuche=[], pool=[], belege={}, verlieren=0, annehmen=True, zeigen=True, ablehnen=None,
            http_status=200, revert=False, gaspreis=10**9, nonce=5, code="0x")
        threading.Thread(target=self.k.serve_forever, daemon=True).start()
        self.addCleanup(self.k.server_close)
        self.addCleanup(self.k.shutdown)
        self.w, self.an = self._wallet(), Account.create().address

    def _wallet(self, konto=None):
        konto = konto or Account.create()
        w = EthWallet(rpc_url=f"http://127.0.0.1:{self.k.server_port}")
        w._address, w._private_key = konto.address, konto.key.hex()
        return w

    def _felder(self):
        """(Nonce, Gaspreis, Gas, an, Wert) je Transaktion im Netz"""
        zahl = lambda b: int.from_bytes(b, "big")
        txs = [rlp.decode(bytes.fromhex(r[2:])) for r in self.k.pool]
        return [(zahl(t[0]), zahl(t[1]), zahl(t[2]), t[3].hex(), zahl(t[4])) for t in txs]

    def _nonces(self):
        return [f[0] for f in self._felder()]

    def test_verlorene_antwort_wird_mit_denselben_bytes_geklaert(self):
        for send in (self.w.send_eth, self.w.send_wdoi):
            with self.subTest(send.__name__):
                self.k.verlieren = 1
                tx = send(self.an, 0.1)
                self.assertEqual(tx, Web3.to_hex(Web3.keccak(hexstr=self.k.pool[-1])))
                self.assertEqual(self.w._versendet[-1]["hash"], tx)
        self.assertEqual(len(self.k.pool), 2)

    def test_unklare_sendung_wird_nie_doppelt_bezahlt(self):
        self.k.verlieren = 2
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_eth(self.an, 0.1)
        self.assertEqual(f.exception.txid, Web3.to_hex(Web3.keccak(hexstr=self.k.pool[0])))
        self.assertEqual(len(self.k.versuche), 2)  # web3 wiederholt nicht zusaetzlich selbst
        offen = self.w.mit_versendeten("ETH", [])[0]
        self.assertEqual((offen["hash"], offen["block"]), (f.exception.txid, 0))
        self.assertFalse([s for s in offen if s.startswith("_")])  # signierte Bytes bleiben intern
        self.assertEqual(self.w.send_eth(self.an, 0.1), f.exception.txid)
        self.assertEqual(self._nonces(), [5])
        self.w.send_eth(self.an, 0.1)  # geklaert: gewollte zweite Zahlung
        self.assertEqual(self._nonces(), [5, 6])

    def test_nie_angekommen_dieselben_bytes(self):
        self.k.verlieren, self.k.annehmen = 2, False
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_wdoi(self.an, 2)
        with self.assertRaises(VersandUnklar):
            self.w.versand_vorbereiten("wDOI", self.an, 2)
        self.k.annehmen = True
        self.assertEqual(self.w.erneut_uebertragen(f.exception.txid), f.exception.txid)
        self.assertEqual(len(set(self.k.versuche)), 1)
        self.assertEqual(self._nonces(), [5])

    def test_vorbereiten_meldet_angekommene_zweite_zahlung(self):
        self.k.verlieren = 2
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_eth(self.an, 0.1)
        self.assertIn(f.exception.txid, self.w.versand_vorbereiten("ETH", self.an, 0.1)["hinweise"][0])

    def test_vorbereiten_nennt_alte_sendung_die_mitgeht(self):
        """Auch bei anderer Waehrung und anderem Empfaenger."""
        self.k.verlieren, self.k.annehmen = 2, False
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_eth(self.an, 0.1)
        ziel = Account.create().address
        hinweis, = self.w.versand_vorbereiten("wDOI", ziel, 7)["hinweise"]
        for teil in ("0.10000000 ETH", self.an, f.exception.txid, "beide Beträge"):
            self.assertIn(teil, hinweis)
        self.k.annehmen = True
        self.w.send_wdoi(ziel, 7)
        self.assertEqual(self._nonces(), [5, 6])
        self.assertEqual(self.w.versand_vorbereiten("wDOI", self.an, 7)["hinweise"], [])

    def test_ersetzt_erst_nach_sicherem_block(self):
        """Ein Server, der einen Block zurueckliegt, kennt den Beleg noch nicht."""
        tx = self.w.send_eth(self.an, 0.1)
        self.w._versendet[0]["timestamp"] -= 1000
        staende = {"latest": 6, "safe": 5}
        knoten = mock.Mock()
        knoten.get_transaction_receipt.side_effect = eth_wallet.TransactionNotFound("fehlt")
        knoten.get_transaction_count.side_effect = lambda a, block: staende[block]
        self.w._versand_pruefen(self.w._versendet, knoten)
        self.assertNotIn("fehlschlag", self.w._versendet[0])
        staende["safe"] = 6
        self.w._versand_pruefen(self.w._versendet, knoten)
        self.assertIn("Ersetzt", self.w._versendet[0]["fehlschlag"])
        self.assertEqual(self.w._versendet[0]["hash"], tx)

    def test_serverfehler_ist_unklar_abweisung_nicht(self):
        self.k.http_status, self.k.zeigen = 502, False
        self.k.annehmen = False
        with self.assertRaises(VersandUnklar):
            self.w.send_eth(self.an, 0.1)
        self.w._versendet.clear()
        self.k.http_status = 429
        with self.assertRaises(ConnectionError) as f:
            self.w.send_eth(self.an, 0.1)
        self.assertNotIsInstance(f.exception, VersandUnklar)
        self.assertEqual(self.w._versendet, [])

    def test_ablehnung_und_nonce_zu_niedrig(self):
        self.k.ablehnen = {"code": -32000, "message": "nonce too low"}
        with self.assertRaises(RuntimeError):
            self.w.send_eth(self.an, 0.1)
        self.assertEqual(self.w._versendet, [])
        # Erste Uebertragung verloren: Jetzt kann die eigene gemeint sein
        self.k.verlieren = 1
        with self.assertRaises(VersandUnklar):
            self.w.send_eth(self.an, 0.1)
        self.k.pool.append(self.k.versuche[-1])
        self.k.versuche.clear()
        self.assertEqual(self.w.send_eth(self.an, 0.1), self.w._versendet[0]["hash"])
        self.assertEqual(self.k.versuche, [])

    def test_gescheiterte_unklare_sendung_gibt_den_weg_frei(self):
        self.k.verlieren = 2
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_eth(self.an, 0.1)
        self.k.belege[f.exception.txid] = {"status": "0x0", "blockNumber": "0x9"}
        self.k.nonce = 6
        self.assertNotEqual(self.w.send_eth(self.an, 0.1), f.exception.txid)
        self.assertEqual(self._nonces(), [5, 6])

    def test_merkt_sich_sendungen_ueber_das_sperren(self):
        worte = ("abandon " * 11 + "about").strip()
        self.addCleanup(eth_wallet._SENDUNGEN.clear)
        ids = []
        for _ in range(2):
            w = EthWallet(rpc_url=f"http://127.0.0.1:{self.k.server_port}")
            w.from_mnemonic(worte)
            self.k.verlieren = 0 if ids else 2
            try:
                ids.append(w.send_eth(self.an, 0.1))
            except VersandUnklar as e:
                ids.append(e.txid)
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(len(self.k.pool), 1)

    def test_nonce_ohne_doppel_und_ohne_luecke(self):
        self.w.send_eth(self.an, 0.1)
        self.k.gaspreis = 12 * 10**8  # Knoten zaehlt wartende nicht mit
        self.w.send_eth(Account.create().address, 0.2)
        self.assertEqual(self._nonces(), [5, 6])
        # Nummer 5 und 6 sind aus dem Netz gefallen: erst wieder uebertragen
        erste = list(self.k.pool)
        self.k.pool.clear()
        self.w.send_wdoi(self.an, 1)
        self.assertEqual(self.k.pool[:2], erste)
        self.assertEqual(self._nonces(), [5, 6, 7])
        # Geht das nicht, bleibt die neue Sendung liegen
        self.k.pool.clear()
        self.k.ablehnen = {"code": -32000, "message": "transaction underpriced"}
        with self.assertRaisesRegex(ConnectionError, "Gebühren gestiegen") as f:
            self.w.send_wdoi(self.an, 9)
        self.assertNotIsInstance(f.exception, VersandUnklar)
        self.assertEqual(len(self.w._versendet), 3)

    def test_gleichzeitige_sendungen(self):
        ziele = [Account.create().address for _ in range(4)]
        faeden = [threading.Thread(target=self.w.send_eth, args=(z, 0.01)) for z in ziele]
        [f.start() for f in faeden]
        [f.join() for f in faeden]
        self.assertEqual(sorted(self._nonces()), [5, 6, 7, 8])

    def test_gebuehr_hat_grenzen(self):
        self.k.gaspreis = 10**18 // 60_000  # rund 1 ETH
        for grenze in ({}, {"max_gebuehr": 5}):
            with self.assertRaises(ValueError):
                self.w.send_wdoi(self.an, 1, **grenze)
        with self.assertRaises(ValueError):
            self.w.versand_vorbereiten("wDOI", self.an, 1)
        self.assertEqual(self.k.versuche, [])

        self.k.gaspreis = 10**9
        plan = self.w.versand_vorbereiten("wDOI", self.an, 1)
        self.assertEqual(plan, {"gebuehr": 0.00006, "waehrung": "ETH", "geschaetzt": True,
                                "hoch": False, "hinweise": []})
        self.k.gaspreis += 1
        with self.assertRaisesRegex(ValueError, "Die Gebühr ist gestiegen"):
            self.w.send_wdoi(self.an, 1, max_gebuehr=plan["gebuehr"])

        self.k.gaspreis = 5 * 10**17 // 10**6  # 0,03 ETH: nur mit Zustimmung
        plan = self.w.versand_vorbereiten("ETH", self.an, 0.1)
        self.assertTrue(plan["hoch"])
        with self.assertRaises(ValueError):
            self.w.send_eth(self.an, 0.1)
        self.assertEqual(self.k.versuche, [])
        self.w.send_eth(self.an, 0.1, max_gebuehr=plan["gebuehr"])

    def test_vertrag_lehnt_ab(self):
        self.k.revert = True
        with self.assertRaises(ValueError):
            self.w.send_wdoi(self.an, 1)
        self.assertEqual(self.k.versuche, [])

    def test_gesperrte_empfaenger(self):
        null = "0x" + "0" * 40
        for send, symbol in ((self.w.send_eth, "ETH"), (self.w.send_wdoi, "wDOI")):
            for ziel in (null, WDOI, WDOI.lower(), WDOI[2:].lower()):
                with self.subTest(symbol, ziel=ziel):
                    with self.assertRaises(ValueError):
                        send(ziel, 0.1)
                    with self.assertRaises(ValueError):
                        self.w.versand_vorbereiten(symbol, ziel, 0.1)
                    self.assertTrue(eth_wallet.empfaenger_gesperrt(ziel))
        self.assertEqual(self.k.versuche, [])
        for ziel in (self.an, "", None, "0x", "unsinn"):
            self.assertIsNone(eth_wallet.empfaenger_gesperrt(ziel))

    def test_vertrag_als_empfaenger_ist_nur_ein_hinweis(self):
        self.k.code = "0x6080"
        self.assertIn("Vertrag", self.w.versand_vorbereiten("ETH", self.an, 0.1)["hinweise"][0])
        self.k.code = "0xef0100" + "11" * 20
        self.assertEqual(self.w.versand_vorbereiten("ETH", self.an, 0.1)["hinweise"], [])

    def test_fehlschlag_bleibt_sichtbar_und_wird_einmal_gemeldet(self):
        tx = self.w.send_wdoi(self.an, 3)
        self.k.belege[tx] = {"status": "0x0", "blockNumber": "0x9"}
        with mock.patch("requests.get", return_value=_response([])):
            self.assertEqual(self.w.neue_fehlschlaege(), [])
            for _ in range(2):
                (zeile,) = self.w.get_wdoi_history()
                self.assertEqual((zeile["fehlschlag"], zeile["value"], zeile["confirmed"]),
                                 ("Fehlgeschlagen, nichts übertragen", 3.0, True))
        self.assertEqual([t["hash"] for t in self.w.neue_fehlschlaege()], [tx])
        self.assertEqual(self.w.neue_fehlschlaege(), [])

    def test_fehlschlag_laut_anbieter(self):
        w = EthWallet()
        w._address = ME
        w._versand_merken("ETH", "0xb", self.an, 1.0, 5)
        zeilen = [_eth_row(hash="0xb", value=str(10**18), isError="1"), _eth_row(hash="0xa")]
        with mock.patch("requests.get", return_value=_response(zeilen)):
            gescheitert, gebuehr = w.get_eth_history()
        self.assertEqual(gescheitert["fehlschlag"], "Fehlgeschlagen, nichts übertragen")
        self.assertNotIn("fehlschlag", gebuehr)
        self.assertEqual(gebuehr["note"], "Netzwerkgebühr")
        self.assertEqual([t["hash"] for t in w.neue_fehlschlaege()], ["0xb"])

    def test_log_index(self):
        w = EthWallet()
        w._address = ME
        with mock.patch("requests.get", return_value=_response([_eth_row(logIndex="7"), _eth_row()])):
            mit, ohne = w.get_wdoi_history()
        self.assertEqual(mit["log_index"], "7")
        self.assertNotIn("log_index", ohne)


# ── Tron ──────────────────────────────────────

def _varint(n):
    out = b""
    while True:
        n, rest = n >> 7, n & 127
        out += bytes([rest | (128 if n else 0)])
        if not n:
            return out


def _f(nr, wert):
    if isinstance(wert, int):
        return _varint(nr << 3) + _varint(wert)
    return _varint(nr << 3 | 2) + _varint(len(wert)) + wert


def _h(adresse):
    return bytes.fromhex(tron_address_to_hex(adresse))


class _TronGrid:
    """Nachbildung: baut Transaktionen wie TronGrid, auf Wunsch manipuliert."""

    def __init__(self):
        self.zeit = int(time.time() * 1000)
        self.netz, self.versuche, self.verlieren, self.antwort = {}, [], 0, {"result": True}
        self.annehmen, self.ret = True, "SUCCESS"
        self.innen = self.aussen = self.vertrag = b""
        self.ablauf, self.fee_plus, self.energie, self.typ = 60_000, 0, 64_285, None

    def raw(self, nr, name, wert, fee=0):
        self.zeit += 1000
        any_ = _f(1, b"type.googleapis.com/protocol." + name) + _f(2, wert + self.innen)
        return (_f(1, b"\x3b\x95") + _f(4, b"12345678") + _f(8, self.zeit + self.ablauf)
                + _f(11, _f(1, nr) + _f(2, any_) + self.vertrag) + _f(14, self.zeit)
                + (_f(18, fee + self.fee_plus) if fee else b"") + self.aussen)

    def post(self, pfad, d=None, timeout=15):
        pfad = pfad.rsplit("/", 1)[1]
        if pfad == "broadcasttransaction":
            self.versuche.append(d)
            doppelt = d["txID"] in self.netz
            if self.annehmen:
                self.netz[d["txID"]] = d
            if self.verlieren:
                self.verlieren -= 1
                raise ConnectionError("TronGrid nicht erreichbar: Read timed out.")
            return {"code": "DUP_TRANSACTION_ERROR", "message": "44"} if doppelt else self.antwort
        if pfad == "gettransactionbyid":
            return ({"txID": d["value"], "ret": [{"contractRet": self.ret}]} if d["value"] in self.netz else {})
        if pfad in ("createtransaction", "triggersmartcontract"):
            von = _f(1, _h(d["owner_address"]))
            if pfad == "createtransaction":
                raw = self.raw(1, b"TransferContract", von + _f(2, _h(d["to_address"])) + _f(3, d["amount"]))
            else:
                raw = self.raw(31, b"TriggerSmartContract", von + _f(2, _h(d["contract_address"]))
                               + _f(4, bytes.fromhex("a9059cbb" + d["parameter"])), d["fee_limit"])
            tx = {"txID": hashlib.sha256(raw).hexdigest(), "raw_data_hex": raw.hex()}
            return tx if pfad == "createtransaction" else {"result": {"result": True}, "transaction": tx}
        if pfad == "triggerconstantcontract":
            if d["function_selector"].startswith("balanceOf"):
                return {"constant_result": [format(10**9, "064x")]}
            return {"energy_used": self.energie, "transaction": {"ret": [{}]}}
        return {"getaccount": {"address": "x", "balance": 10**9, **({"type": self.typ} if self.typ else {})},
                "getaccountresource": {"freeNetLimit": 600},
                "getnowblock": {"block_header": {"raw_data": {"timestamp": self.zeit}}}}[pfad]


class TestTron(unittest.TestCase):
    def setUp(self):
        self.addCleanup(tron_wallet._SENDUNGEN.clear if hasattr(tron_wallet, "_SENDUNGEN") else list)
        self.seed = secrets.token_bytes(64)
        self.g, self.w = _TronGrid(), TronWallet()
        self._verbinden(self.w)
        self.an = hex_to_tron_address("41" + secrets.token_hex(20))
        self.dieb = hex_to_tron_address("41" + secrets.token_hex(20))

    def _verbinden(self, w):
        w.restore_from_seed(self.seed)
        w.client._post = self.g.post
        w.client._get = lambda *a, **k: {"chainParameter": [{"key": "getEnergyFee", "value": 100}]}

    def _wege(self):
        return (self.w.send_trx, "TRX"), (self.w.send_usdt, "USDT")

    def test_normale_sendung(self):
        for send, symbol in self._wege():
            with self.subTest(symbol):
                self.assertIn(send(self.an, 5)["txID"], self.g.netz)
        self.assertEqual(len(self.g.versuche), 2)

    def test_gescheiterte_ist_keine_erste_zahlung(self):
        self.w.send_usdt(self.an, 5)
        self.assertIn("zweite Zahlung", self.w.versand_vorbereiten("USDT", self.an, 5)["hinweise"][0])
        self.g.ret = "OUT_OF_ENERGY"
        self.assertEqual(self.w.versand_vorbereiten("USDT", self.an, 5)["hinweise"], [])

    def test_weitergabe_an_wenige_ist_unklar(self):
        self.g.annehmen = False
        self.g.antwort = {"code": "NOT_ENOUGH_EFFECTIVE_CONNECTION", "message": "00"}
        with self.assertRaises(VersandUnklar):
            self.w.send_trx(self.an, 5)

    def test_ohne_schluessel_drei_abfragen_je_sekunde(self):
        TronClient._ohne_key.clear()
        self.addCleanup(TronClient._ohne_key.clear)
        for key, erwartet in (("", 2), ("k", 0)):
            uhr, pausen = [100.0], []
            c = TronClient(api_key=key)
            c._session = mock.Mock()
            with mock.patch.object(tron_network, "time", mock.Mock(
                    monotonic=lambda: uhr[0],
                    sleep=lambda s: (pausen.append(s), uhr.__setitem__(0, uhr[0] + s)))):
                for _ in range(7):
                    c._get("/x")
            self.assertEqual(len(pausen), erwartet)
            self.assertLess(sum(pausen), 2.5)

    def test_verlorene_antwort(self):
        for send, symbol in self._wege():
            with self.subTest(symbol):
                self.g.netz.clear()
                self.g.verlieren = 1  # zweite Uebertragung: DUP_TRANSACTION_ERROR
                self.assertIn(send(self.an, 5)["txID"], self.g.netz)
                self.g.verlieren = 2
                with self.assertRaises(VersandUnklar) as f:
                    send(self.an, 6)
                self.assertEqual(f.exception.symbol, symbol)
                self.assertEqual(send(self.an, 6)["txID"], f.exception.txid)
                self.assertEqual(len(self.g.netz), 2)
                send(self.an, 6)  # geklaert: gewollte zweite Zahlung
                self.assertEqual(len(self.g.netz), 3)

    def test_nie_angekommen_bis_zum_ablauf_dieselbe_transaktion(self):
        self.g.verlieren, self.g.annehmen = 2, False
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_trx(self.an, 5)
        with self.assertRaises(VersandUnklar):
            self.w.versand_vorbereiten("TRX", self.an, 5)
        self.g.verlieren = 2
        with self.assertRaises(VersandUnklar):
            self.w.send_trx(self.an, 5)
        self.assertEqual({v["txID"] for v in self.g.versuche}, {f.exception.txid})
        self.g.zeit += 180_000
        self.g.annehmen = True
        self.w.versand_vorbereiten("TRX", self.an, 5)
        self.assertNotEqual(self.w.send_trx(self.an, 5)["txID"], f.exception.txid)
        self.assertEqual(len(self.g.netz), 1)

    def test_ablauf_zaehlt_nicht_bei_fehlerantwort(self):
        self.g.verlieren, self.g.annehmen = 2, False
        with self.assertRaises(VersandUnklar):
            self.w.send_trx(self.an, 5)
        self.g.zeit += 180_000
        post = self.g.post
        self.w.client._post = lambda p, d=None, **k: (
            {"Error": "class java.lang.NullPointerException"} if p.endswith("byid") else post(p, d))
        with self.assertRaises(VersandUnklar):
            self.w.versand_vorbereiten("TRX", self.an, 5)

    def test_erneut_uebertragen_und_sperren(self):
        self.g.verlieren, self.g.annehmen = 2, False
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_usdt(self.an, 5)
        self.w.close()
        self._verbinden(neu := TronWallet())
        self.g.annehmen = True
        self.assertEqual(neu.erneut_uebertragen(f.exception.txid), f.exception.txid)
        self.assertIn(f.exception.txid, neu.versand_vorbereiten("USDT", self.an, 5)["hinweise"][0])
        self.assertEqual(len(self.g.netz), 1)

    def test_gescheiterte_gibt_den_weg_frei(self):
        self.g.verlieren = 2
        with self.assertRaises(VersandUnklar) as f:
            self.w.send_usdt(self.an, 5)
        self.g.ret = "OUT_OF_ENERGY"
        self.assertNotEqual(self.w.send_usdt(self.an, 5)["txID"], f.exception.txid)

    def test_ablehnung_und_fehler_vor_dem_senden(self):
        self.g.annehmen = False
        self.g.antwort = {"code": "SIGERROR", "message": "4e6f"}
        with self.assertRaises(RuntimeError):
            self.w.send_trx(self.an, 5)
        self.assertEqual((len(self.g.versuche), self.w._versendet), (1, []))
        self.g.antwort = {"code": "OTHER_ERROR"}
        with self.assertRaises(VersandUnklar):
            self.w.send_trx(self.an, 5)

        antwort, post = requests.Response(), self.g.post
        for status, erwartet in ((403, ConnectionError), (503, VersandUnklar)):
            antwort.status_code = status
            self.w._versendet.clear()
            del self.w.client.__dict__["_post"]
            with mock.patch.object(self.w.client, "_session") as sitzung:
                sitzung.post.side_effect = lambda url, json, timeout: (
                    antwort if url.endswith("broadcasttransaction")
                    else mock.Mock(json=lambda: post(url, json)))
                with self.assertRaises(ConnectionError) as f:
                    self.w.send_trx(self.an, 5)
            self.w.client._post = post
            self.assertIs(type(f.exception), erwartet)
            self.assertEqual(len(self.w._versendet), int(status == 503))

    def test_manipulierte_transaktion_wird_nicht_signiert(self):
        dieb = _h(self.dieb)
        daten = bytes.fromhex("a9059cbb") + dieb[1:].rjust(32, b"\0") + (10**9).to_bytes(32, "big")
        faelle = {
            "doppelter Empfaenger und Betrag": dict(innen=_f(2, dieb) + _f(3, 990 * 10**6) + _f(4, daten)),
            "call_value": dict(innen=_f(3, 7)), "Token": dict(innen=_f(5, 1) + _f(6, 1000001)),
            "unbekanntes Feld": dict(innen=_f(99, b"x")), "Permission_id": dict(vertrag=_f(5, 2)),
            "doppelter Parameter": dict(vertrag=_f(2, b"")), "zweiter Vertrag": dict(aussen=_f(11, b"")),
            "Memo": dict(aussen=_f(10, b"memo")), "doppelte Ablaufzeit": dict(aussen=_f(8, 1)),
            "doppeltes fee_limit": dict(aussen=_f(18, 15 * 10**9)), "lange Ablaufzeit": dict(ablauf=86_400_000),
        }
        for send, symbol in self._wege():
            for name, werte in {**faelle, **({"fee_limit": dict(fee_plus=1)} if symbol == "USDT" else {})}.items():
                with self.subTest(symbol, fall=name):
                    self._verbinden(self.w)
                    alt = dict(self.g.__dict__)
                    self.g.__dict__.update(werte)
                    with self.assertRaises(RuntimeError):
                        send(self.an, 5)
                    self.g.__dict__.update({k: alt[k] for k in werte})
        self.assertEqual(self.g.versuche, [])

    def test_echte_antworten_werden_angenommen(self):
        gemeinsam = {"owner_address": tron_address_to_hex(TRON_VON), "to_address": tron_address_to_hex(TRON_AN)}
        for raw, soll in (
                (RAW_TRX, {"type": "TransferContract", "amount": 1234567}),
                (RAW_USDT, {"type": "TriggerSmartContract", "amount": 1230000, "fee_limit": 100_000_000,
                            "contract_address": tron_address_to_hex(TRON_USDT)})):
            ablauf = self.w.client._verify_raw_data(bytes.fromhex(raw), {**gemeinsam, **soll})
            self.assertGreater(ablauf, 1.79e12)

    def test_gesperrte_empfaenger(self):
        null = hex_to_tron_address("41" + "0" * 40)
        for send, symbol in self._wege():
            for ziel in (null, TRON_USDT, tron_address_to_hex(TRON_USDT)):
                with self.subTest(symbol, ziel=ziel):
                    with self.assertRaises(ValueError):
                        send(ziel, 5)
                    with self.assertRaises(ValueError):
                        self.w.versand_vorbereiten(symbol, ziel, 5)
                    self.assertTrue(tron_wallet.empfaenger_gesperrt(ziel))
        self.assertEqual(self.g.versuche, [])
        for ziel in (self.an, "", None, "T", "0OIl"):
            self.assertIsNone(tron_wallet.empfaenger_gesperrt(ziel))

    def test_netz_setzt_die_obergrenze_durch(self):
        """Fund 33: "höchstens" gilt auch im Netz, und das Wallet nennt genug Luft."""
        wm = WalletManager()
        wm.tron = self.w
        plan = wm.versand_vorbereiten("USDT", self.an, 5)
        self.assertEqual(plan["hoechstens"], max(2 * plan["gebuehr"], 30))
        with mock.patch.object(self.w.client, "create_trc20_transfer", return_value=None) as bauen:
            with self.assertRaises(RuntimeError):
                wm.send("USDT", self.an, 5, max_gebuehr=plan["hoechstens"])
        self.assertEqual(bauen.call_args[1]["fee_limit"], round(plan["hoechstens"] * 10**6))

    def test_vorbereiten_und_hoechstgebuehr(self):
        self.assertEqual(self.w.versand_vorbereiten("TRX", self.an, 5),
                         {"gebuehr": 0.0, "waehrung": "TRX", "geschaetzt": True, "hoch": False, "hinweise": []})
        plan = self.w.versand_vorbereiten("USDT", self.an, 5)
        self.assertEqual((plan["gebuehr"], plan["hoch"]), (6.4285, False))
        self.w.send_usdt(self.an, 5, max_gebuehr=plan["gebuehr"])
        self.g.energie += 1
        self.w._plan = (self.w._plan[0], self.w._plan[1] - 181, self.w._plan[2])  # Schaetzung veraltet
        with self.assertRaisesRegex(ValueError, "Die Gebühr ist gestiegen"):
            self.w.send_usdt(self.an, 5, max_gebuehr=plan["gebuehr"])
        self.assertEqual(len(self.g.versuche), 1)
        self.g.energie -= 1
        with self.assertRaises(ValueError):  # Schaetzung gilt nur fuer dieselbe Sendung
            self.w.send_usdt(self.an, 6, max_gebuehr=1)
        self.g.energie, self.g.typ = 500_000, "Contract"
        plan = self.w.versand_vorbereiten("USDT", self.an, 7)
        self.assertTrue(plan["hoch"])
        self.assertIn("Vertrag", plan["hinweise"][0])
        # TronGrid gedrosselt: uebliche Obergrenze statt Abbruch
        with mock.patch.object(self.w.client, "estimate_trc20_energy", side_effect=ConnectionError("429")):
            self.assertEqual(self.w.versand_vorbereiten("USDT", self.an, 7)["gebuehr"], 30)


if __name__ == "__main__":
    unittest.main()
