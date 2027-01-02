# Prueft die DOI-Korrekturen aus 0.9.15: luegender Server, gesperrte
# Empfaenger, Auswahl der Eingaenge, ungeklaerte Sendungen, Adresssuche.
# Offline mit einem nachgebildeten ElectrumX-Server, es wird nichts gesendet.
# Den Versand gegen einen echten Knoten prueft tools/regtest_versand.py.
# Ausfuehren:  python -m unittest tests.test_v0915_doi -v

import json
import logging
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.wallet import doi_wallet
from src.wallet.crypto_utils import (address_to_script_pubkey, base58check_encode,
                                     bech32_encode_segwit, encode_varint, hash256)
from src.wallet.doi_wallet import DoiWallet
from src.wallet.electrumx_client import ElectrumXClient
from src.wallet.fehler import VersandUnklar
from src.wallet.seed_manager import SeedManager
from src.wallet.transaction import UTXO

DOI = 10 ** 8
TEST_MNEMONIC = "abandon " * 11 + "about"
ZIEL = base58check_encode(0x34, b"\x07" * 20)
COINBASE = b"\0" * 32 + b"\xff" * 4

# Ableiten ist langsam, alle Tests benutzen denselben Seed
_ableiten, _schluessel = SeedManager.get_keypair, {}


def _gemerkt(self, index=0, change=0, account=0):
    if (index, change) not in _schluessel:
        _schluessel[index, change] = _ableiten(self, index, change, account)
    return dict(_schluessel[index, change])


def setUpModule():
    SeedManager.get_keypair = _gemerkt
    logging.disable(logging.CRITICAL)


def tearDownModule():
    SeedManager.get_keypair = _ableiten
    logging.disable(logging.NOTSET)


def adresse(index, change=0):
    return _gemerkt(SeedManager().from_mnemonic(TEST_MNEMONIC), index, change)["address"]


def txid(roh: bytes) -> str:
    return hash256(roh)[::-1].hex()


class Server:
    """ElectrumX-Attrappe mit echten Rohtransaktionen."""
    is_connected = True

    def __init__(self):
        self.hoehe = 1000
        self.roh = {}      # txid -> Rohtransaktion
        self.utxos = {}    # Adresse -> Eintraege wie listunspent
        self.benutzt = set()
        self.gesendet = []
        self.antwort = self.auskunft = None
        self.stoerung = {}  # Adresse -> Anzahl Fehler
        self.nr = 0

    def zahlung(self, addr, wert, hoehe=500, vorher=None, script=None, script_sig=b"", witness=False):
        """Legt einen Eingang an, gibt dessen Eintrag zurueck."""
        self.nr += 1
        script = script or address_to_script_pubkey(addr)
        vorher = vorher or struct.pack("<Q", self.nr) + b"\x11" * 24 + b"\0" * 4
        kern = (b"\x01" + vorher + encode_varint(len(script_sig)) + script_sig + b"\xff" * 4
                + b"\x01" + struct.pack("<Q", wert) + encode_varint(len(script)) + script)
        h = txid(b"\x02\0\0\0" + kern + b"\0" * 4)
        self.roh[h] = (b"\x02\0\0\0" + (b"\0\x01" if witness else b"") + kern
                       + (b"\x01\x20" + b"\0" * 32 if witness else b"") + b"\0" * 4).hex()
        eintrag = {"tx_hash": h, "tx_pos": 0, "value": wert, "height": hoehe}
        self.utxos.setdefault(addr, []).append(eintrag)
        self.benutzt.add(addr)
        return eintrag

    def get_history(self, addr):
        if self.stoerung.get(addr):
            self.stoerung[addr] -= 1
            raise RuntimeError("ElectrumX Fehler: {'code': -102, 'message': 'server busy'}")
        return [{"tx_hash": "ab" * 32, "height": 5}] if addr in self.benutzt else []

    def get_balance(self, addr):
        liste = self.utxos.get(addr, [])
        return {"confirmed": sum(u["value"] for u in liste if u["height"] > 0),
                "unconfirmed": sum(u["value"] for u in liste if u["height"] <= 0)}

    def get_utxos(self, addr):
        return self.utxos.get(addr, [])

    def get_raw_transactions(self, hashes):
        return [self.roh.get(h) for h in hashes]

    def get_transaction(self, tx_hash, verbose=True):
        if self.auskunft:
            raise self.auskunft
        if tx_hash not in self.roh:  # Wortlaut der echten Server
            raise RuntimeError("ElectrumX Fehler: {'code': 2, 'message': \"daemon error: DaemonError({'code': "
                               "-5, 'message': 'No such mempool or blockchain transaction.'})\"}")
        return self.roh[tx_hash]

    def get_tip(self):
        return {"height": self.hoehe}

    def broadcast_transaction(self, raw):
        self.gesendet.append(raw)
        if isinstance(self.antwort, Exception):
            raise self.antwort
        return self.antwort or txid(bytes.fromhex(raw))


class DoiTest(unittest.TestCase):
    def setUp(self):
        mock.patch.object(DoiWallet, "GAP_LIMIT", 10).start()
        mock.patch("src.wallet.doi_wallet.time.sleep").start()
        self.addCleanup(mock.patch.stopall)
        self.s = Server()
        self.w = self.wallet()

    def wallet(self, stand=None, suchen=True):
        w = DoiWallet()
        w.restore(TEST_MNEMONIC)
        if stand:
            w.set_state(stand)
        w.electrum = self.s
        if suchen:
            w.discover_addresses()
        return w

    def eingaenge(self, raw):
        """txids der Eingaenge einer gesendeten Transaktion."""
        roh, pos, gefunden = bytes.fromhex(raw), 5, set()
        for _ in range(roh[4]):
            gefunden.add(roh[pos:pos + 32][::-1].hex())
            pos += 37 + roh[pos + 36] + 4
        return gefunden

    def nichts_gesendet(self, text="", fehler=ValueError, betrag=1.0):
        with self.assertRaisesRegex(fehler, text):
            self.w.send(ZIEL, betrag)
        self.assertEqual(self.s.gesendet, [])


class TestLuegenderServer(DoiTest):
    def test_lange_tx_hash(self):                                                  # Fund 12
        e = self.s.zahlung(adresse(0), 50 * DOI)
        e["tx_hash"] = "ab" * 150
        self.nichts_gesendet("ungültige Angaben")

    def test_utxo_streng(self):
        gut = ("ab" * 32, 0, 5, "N", 0)
        self.assertEqual(len(UTXO(*gut).outpoint), 36)
        for stelle, werte in ((0, (None, "", "ab" * 31, "ab" * 33, "zz" * 32, "ab" * 32 + "\n", b"ab" * 32)),
                              (1, (-1, 2 ** 32, 1.0, True, "0", None)),
                              (2, (0, -5, 5.0, True, "5", 21 * 10 ** 14 + 1, None)),
                              (4, ("5", None, 1.5))):
            for wert in werte:
                teile = list(gut)
                teile[stelle] = wert
                with self.subTest(stelle=stelle, wert=wert), self.assertRaises(ValueError):
                    UTXO(*teile)

    def test_zu_kleiner_betrag(self):                                              # Fund 13
        self.s.zahlung(adresse(0), 50 * DOI)["value"] = 2 * DOI
        self.nichts_gesendet("falschen Betrag")

    def test_gefaelschte_vorgaenger(self):
        e = self.s.zahlung(adresse(0), 50 * DOI)
        h, roh = e["tx_hash"], self.s.roh[e["tx_hash"]]
        e["value"] = 2 * DOI
        klein = roh.replace(struct.pack("<Q", 50 * DOI).hex(), struct.pack("<Q", 2 * DOI).hex())
        self.assertNotEqual(klein, roh)
        for falsch in (klein, roh[:-10], "", "xyz", 5, {}):
            self.s.roh[h] = falsch
            with self.subTest(falsch=falsch):
                self.nichts_gesendet("falsche Vorgänger")

    def test_falscher_ausgang(self):
        self.s.zahlung(adresse(0), 50 * DOI)["tx_pos"] = 1
        self.nichts_gesendet("falschen Betrag")

    def test_vorgaenger_mit_witness(self):
        self.s.zahlung(adresse(0), 50 * DOI, witness=True)
        self.assertEqual(self.w.send(ZIEL, 1.0)["status"], "broadcast")

    def test_geprueftes_bleibt_gemerkt(self):
        for i in range(3):
            self.s.zahlung(adresse(i), 50 * DOI)
        with mock.patch.object(self.s, "get_raw_transactions",
                               side_effect=self.s.get_raw_transactions) as abruf:
            self.w.versand_vorbereiten(ZIEL, 120.0)
            self.assertEqual(self.w.send(ZIEL, 120.0)["inputs"], 3)
        self.assertEqual(abruf.call_count, 1)  # alle drei zusammen, danach gemerkt


class TestAuswahl(DoiTest):
    def test_unreife_coinbase_ausgelassen(self):                                    # Fund 16
        reif = self.s.zahlung(adresse(0), 10 * DOI)
        for hoehe in (902, 950, 1000):  # 99, 51 und 1 Bestaetigung
            self.s.zahlung(adresse(1), 50 * DOI, hoehe, vorher=COINBASE)
        self.assertEqual(self.w.send(ZIEL, 5.0)["status"], "broadcast")
        self.assertEqual(self.eingaenge(self.s.gesendet.pop()), {reif["tx_hash"]})
        self.nichts_gesendet("Weitere 150.0 DOI sind gerade nicht verwendbar", betrag=20.0)

    def test_reife_coinbase_verwendet(self):
        self.s.zahlung(adresse(0), 50 * DOI, 901, vorher=COINBASE)  # 100 Bestaetigungen
        self.assertEqual(self.w.send(ZIEL, 5.0)["status"], "broadcast")

    def test_fremde_unbestaetigte_nie(self):                                        # Fund 17
        fest = self.s.zahlung(adresse(0), 10 * DOI)
        self.s.zahlung(adresse(1), 100 * DOI, 0)
        self.w.send(ZIEL, 5.0)
        self.assertEqual(self.eingaenge(self.s.gesendet.pop()), {fest["tx_hash"]})
        self.nichts_gesendet("nicht verwendbar", betrag=20.0)

    def test_eigenes_wechselgeld_nachrangig(self):
        fest = self.s.zahlung(adresse(0), 10 * DOI)
        pub = _schluessel[0, 0]["public_key"]
        sig = bytes([71]) + b"\x30" * 71 + bytes([33]) + pub
        eigen = self.s.zahlung(adresse(0, 1), 100 * DOI, 0, script_sig=sig)
        self.w.send(ZIEL, 5.0)
        self.assertEqual(self.eingaenge(self.s.gesendet[-1]), {fest["tx_hash"]})
        self.assertIn("unbestätigt", self.w.versand_vorbereiten(ZIEL, 50.0)["hinweise"][0])
        self.w.send(ZIEL, 50.0)
        self.assertEqual(self.eingaenge(self.s.gesendet[-1]), {fest["tx_hash"], eigen["tx_hash"]})
        # Derselbe Ausgang aus fremder Hand zaehlt nicht
        fremd = bytes([71]) + b"\x30" * 71 + bytes([33]) + b"\x02" * 33
        self.s.utxos[adresse(0, 1)] = []
        self.s.zahlung(adresse(0, 1), 100 * DOI, 0, script_sig=fremd)
        with self.assertRaises(ValueError):
            self.w.send(ZIEL, 50.0)

    def test_name_ausgelassen(self):
        a = adresse(0)
        name = bytes.fromhex("5a01610162" + "6d75") + address_to_script_pubkey(a)
        self.s.zahlung(a, 50 * DOI, script=name)
        gut = self.s.zahlung(adresse(1), 10 * DOI)
        self.w.send(ZIEL, 5.0)
        self.assertEqual(self.eingaenge(self.s.gesendet[-1]), {gut["tx_hash"]})

    def test_nicht_lieferbare_und_wertlose_ausgelassen(self):
        del self.s.roh[self.s.zahlung(adresse(0), 50 * DOI)["tx_hash"]]
        self.s.zahlung(adresse(0), 0)
        gut = self.s.zahlung(adresse(1), 10 * DOI)
        self.w.send(ZIEL, 5.0)
        self.assertEqual(self.eingaenge(self.s.gesendet[-1]), {gut["tx_hash"]})

    def test_netzfehler_ist_kein_leeres_wallet(self):
        with mock.patch.object(self.s, "get_utxos", side_effect=ConnectionError("weg")):
            self.nichts_gesendet("nichts gesendet", ConnectionError)


class TestVorbereiten(DoiTest):
    def test_zu_viele_kleine_eingaenge(self):
        """Mehr als 100.000 Byte leitet kein Knoten weiter."""
        for _ in range(700):
            self.s.zahlung(adresse(0), DOI)
        with self.assertRaisesRegex(ValueError, "höchstens etwa") as f:
            self.w.versand_vorbereiten(ZIEL, 690)
        moeglich = float(str(f.exception).split("etwa ")[1].split(" DOI")[0])
        self.assertGreater(moeglich, 660)
        self.assertLessEqual(self.w.send(ZIEL, moeglich, dry_run=True)["size_bytes"], 100_000)
        self.nichts_gesendet("höchstens etwa", betrag=690)

    def test_gebuehr_ohne_nebenwirkung(self):
        self.s.zahlung(adresse(0), 50 * DOI)
        stand = self.w.get_state()
        with mock.patch("src.wallet.transaction._ecdsa_sign") as signieren:
            plan = self.w.versand_vorbereiten(ZIEL, 1.0)
            with self.assertRaisesRegex(ValueError, "Gebühr ist gestiegen"):
                self.w.send(ZIEL, 1.0, max_gebuehr=plan["gebuehr"] - 1e-8)
        signieren.assert_not_called()
        self.assertEqual((self.s.gesendet, self.w.get_state()), ([], stand))
        self.assertEqual(plan, {"gebuehr": 0.000226, "waehrung": "DOI", "geschaetzt": False,
                                "hoch": False, "hinweise": []})
        r = self.w.send(ZIEL, 1.0, max_gebuehr=plan["gebuehr"])
        self.assertEqual((r["status"], r["fee_doi"]), ("broadcast", plan["gebuehr"]))
        self.assertTrue(self.w.versand_vorbereiten(ZIEL, 0.0001)["hoch"])

    def test_zu_wenig_guthaben_verbraucht_keinen_index(self):
        self.s.zahlung(adresse(0), DOI)
        stand = self.w.get_state()
        for aufruf in (self.w.versand_vorbereiten, self.w.send):
            with self.assertRaises(ValueError):
                aufruf(ZIEL, 5.0)
        self.assertEqual(self.w.get_state(), stand)

    def test_taproot_gesperrt(self):                                                # Fund 14
        self.s.zahlung(adresse(0), 50 * DOI)
        for version in (1, 2, 16):
            ziel = bech32_encode_segwit("dc", version, b"\x07" * 32)
            for name in ("send", "versand_vorbereiten"):
                with self.assertRaisesRegex(ValueError, "Taproot"):
                    getattr(self.w, name)(ziel, 1.0)
            self.assertIn("nicht gesendet", doi_wallet.empfaenger_gesperrt(ziel.upper()))
        self.assertEqual(self.s.gesendet, [])
        for ziel in ("", "dc1p", ZIEL, bech32_encode_segwit("dc", 0, b"\x07" * 20)):
            self.assertIsNone(doi_wallet.empfaenger_gesperrt(ziel))


class TestUngeklaert(DoiTest):
    def setUp(self):
        super().setUp()
        self.s.zahlung(adresse(0), 50 * DOI)

    def unklar(self, antwort):
        self.s.antwort = antwort
        with self.assertRaises(VersandUnklar) as f:
            self.w.send(ZIEL, 1.0)
        self.s.antwort = None
        self.assertEqual(f.exception.txid, txid(bytes.fromhex(self.s.gesendet[-1])))
        return f.exception.txid

    def test_ohne_eindeutige_antwort(self):
        for antwort in (ConnectionError("timed out"), "ab" * 32, AttributeError("x"),
                        RuntimeError("ElectrumX Fehler: {'code': -102, 'message': 'server busy'}")):
            with self.subTest(antwort=antwort):
                self.unklar(antwort)
                self.w._ungeklaert.clear()

    def test_gleiche_sendung_erst_nach_klaerung(self):
        h = self.unklar(ConnectionError("timed out"))
        for aufruf in (self.w.versand_vorbereiten, self.w.send):
            with self.assertRaises(VersandUnklar) as f:
                aufruf(ZIEL, 1.0)
            self.assertEqual(f.exception.txid, h)
        self.assertEqual(len(self.s.gesendet), 1)
        self.assertEqual(self.w.versand_vorbereiten(ZIEL, 2.0)["hinweise"], [])  # andere Sendung

        # Nie angekommen: nach der Wartezeit gehen genau dieselben Bytes noch einmal
        self.w.UNGEKLAERT_SEK = 0
        self.assertIn("wiederholt", self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"][0])
        self.assertEqual(self.w.send(ZIEL, 1.0)["txid"], h)
        self.assertEqual(self.s.gesendet[0], self.s.gesendet[1])
        self.assertNotEqual(self.w.send(ZIEL, 1.0)["txid"], h)  # danach wieder eine neue

    def test_hinweis_wenn_angekommen(self):
        h = self.unklar(ConnectionError("timed out"))
        self.s.roh[h] = self.s.gesendet[0]
        self.assertIn("zweite Zahlung", self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"][0])

    def test_kommt_nach_der_vorschau_doch_noch_an(self):
        """Zugesagt war eine Wiederholung: Dann darf keine zweite Zahlung hinausgehen."""
        self.s.zahlung(adresse(1), 50 * DOI)
        h = self.unklar(ConnectionError("timed out"))
        self.w.UNGEKLAERT_SEK = 0
        self.assertIn("doppelt gezahlt wird nicht", self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"][0])
        self.s.roh[h] = self.s.gesendet[0]
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, h):
                self.w.send(ZIEL, 1.0)
        self.assertEqual(len(self.s.gesendet), 1)
        # Erst nach ausdruecklichem Hinweis
        self.assertIn("zweite Zahlung", self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"][0])
        self.assertNotEqual(self.w.send(ZIEL, 1.0)["txid"], h)

    def test_ueberlasteter_server_ist_keine_auskunft(self):
        h = self.unklar(ConnectionError("timed out"))
        self.w.UNGEKLAERT_SEK = 0
        self.s.auskunft = RuntimeError("ElectrumX Fehler: {'code': -102, 'message': 'server busy'}")
        for aufruf in (self.w.versand_vorbereiten, self.w.send):
            with self.assertRaises(VersandUnklar) as f:
                aufruf(ZIEL, 1.0)
            self.assertEqual(f.exception.txid, h)
        self.assertEqual(len(self.s.gesendet), 1)

    def test_abgelehnte_sendung_mit_anderen_eingaengen(self):
        """Ein Server kann die Ablehnung erfinden und den Eingang danach verschweigen."""
        self.s.antwort = RuntimeError("ElectrumX Fehler: {'code': 1, 'message': 'rejected'}")
        h = self.w.send(ZIEL, 1.0)["txid"]
        self.assertEqual(self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"], [])  # gleicher Eingang
        self.s.utxos.clear()
        self.s.zahlung(adresse(1), 50 * DOI)
        self.assertIn(h, self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"][0])
        self.s.antwort = None
        self.w.send(ZIEL, 1.0)
        self.s.utxos.clear()
        self.s.zahlung(adresse(1), 50 * DOI)
        self.assertEqual(self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"], [])

    def test_eingang_verschwindet_nach_der_vorschau(self):
        """Auch zwischen Vorschau und Senden darf keine unabhaengige zweite Sendung entstehen."""
        self.s.antwort = RuntimeError("ElectrumX Fehler: {'code': 1, 'message': 'rejected'}")
        h = [self.w.send(ZIEL, 1.0)["txid"]]
        self.assertEqual(self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"], [])

        def anderer_eingang():
            self.s.utxos.clear()
            self.s.zahlung(adresse(1), 50 * DOI)
        anderer_eingang()
        vorher = len(self.s.gesendet)
        with self.assertRaisesRegex(ValueError, "neu prüfen"):
            self.w.send(ZIEL, 1.0)
        self.assertEqual(len(self.s.gesendet), vorher)
        # Mit Hinweis geht es, und auch nach der zweiten Ablehnung ist die erste nicht vergessen
        self.assertIn(h[0], self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"][0])
        h.append(self.w.send(ZIEL, 1.0)["txid"])
        anderer_eingang()
        hinweise = " ".join(self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"])
        for txid in h:
            self.assertIn(txid, hinweise)
        # Auch eine Wiederholung verspricht dann nicht, dass nur einmal gezahlt wird
        self.s.antwort = ConnectionError("timed out")
        with self.assertRaises(VersandUnklar):
            self.w.send(ZIEL, 1.0)
        self.w.UNGEKLAERT_SEK = 0
        hinweise = " ".join(self.w.versand_vorbereiten(ZIEL, 1.0)["hinweise"])
        self.assertIn("Genau sie wird wiederholt.", hinweise)
        self.assertNotIn("doppelt", hinweise)
        for txid in h:
            self.assertIn(txid, hinweise)

    def test_wiederholung_nennt_ihre_sendung(self):
        h = self.unklar(ConnectionError("timed out"))
        self.w.UNGEKLAERT_SEK = 0
        self.assertEqual(self.w.versand_vorbereiten(ZIEL, 1.0)["wiederholt"], h)
        self.assertNotIn("wiederholt", self.w.versand_vorbereiten(ZIEL, 2.0))

    def test_antwort_kaputt_nach_gelungener_sendung(self):
        with mock.patch.object(self.s, "get_balance", side_effect=AttributeError("None")):
            self.assertEqual(self.w.send(ZIEL, 1.0)["status"], "broadcast")


class TestSuche(DoiTest):
    def test_abgebrochene_suche_wird_nachgeholt(self):                              # Fund 18
        self.s.zahlung(adresse(9, 1), 7 * DOI)
        self.s.stoerung[adresse(4, 1)] = 3
        w = self.wallet()
        saldo = w.get_balance(force_refresh=True)
        self.assertEqual((saldo["confirmed_doi"], saldo["complete"]), (0, False))
        self.assertTrue(w.nachsuche_noetig)
        self.assertTrue(w.nachsuche())
        saldo = w.get_balance(force_refresh=True)
        self.assertEqual((saldo["confirmed_doi"], saldo["complete"]), (7.0, True))
        self.assertFalse(w.nachsuche_noetig)
        self.assertFalse(w.nachsuche())

    def test_tiefensuche_einmal_bei_altem_stand(self):                              # Fund 1
        self.s.zahlung(adresse(51, 1), 123 * DOI)
        alt = {"version": 1, "network": "doichain-mainnet", "receive_index": 5, "change_index": 5}
        w = self.wallet(alt)
        # Die ausstehende Tiefensuche allein macht den Saldo nicht unvollstaendig
        saldo = w.get_balance(force_refresh=True)
        self.assertEqual((saldo["confirmed_doi"], saldo["complete"]), (0, True))
        self.assertFalse(w.get_state()["deep_scan_done"])
        # Abbruch zaehlt nicht als erledigt
        self.s.stoerung[adresse(30, 1)] = 3
        self.assertFalse(w.nachsuche())
        self.assertFalse(w.get_state()["deep_scan_done"])
        self.assertTrue(w.get_balance()["complete"])
        self.assertTrue(w.nachsuche())
        self.assertEqual(w.get_balance(force_refresh=True)["confirmed_doi"], 123.0)
        stand = json.loads(json.dumps(w.get_state()))
        self.assertTrue(stand["deep_scan_done"])
        w = self.wallet(stand)
        self.assertEqual(w.get_balance(force_refresh=True)["confirmed_doi"], 123.0)
        self.assertFalse(w.nachsuche_noetig)

    def test_ausgegebene_adressen_ueberleben_neustart(self):                        # Fund 19
        for _ in range(15):  # Suchfenster im Test: 10
            letzte = self.w.get_new_receive_address()
        w = self.wallet(json.loads(json.dumps(self.w.get_state())))
        self.assertIn(letzte, w._watch)
        self.assertEqual(w.empfangsadresse()[0], letzte)
        self.s.zahlung(letzte, 7 * DOI)
        self.assertEqual(w.get_balance(force_refresh=True)["confirmed_doi"], 7.0)
        w = self.wallet(json.loads(json.dumps(w.get_state())))
        self.assertEqual(w.get_balance(force_refresh=True)["confirmed_doi"], 7.0)

    def test_ausgegebene_adressen_aus_alter_datei(self):
        """Dateien vor 0.9.15 kennen nur receive_index."""
        alt = {"receive_index": 15, "change_index": 5, "deep_scan_done": True}
        for _ in range(2):  # auch nach einem weiteren Neustart
            w = self.wallet(alt)
            self.assertIn(adresse(14), w._watch)
            self.assertNotIn(adresse(15), w._watch)
            self.assertEqual(w.empfangsadresse(), (adresse(0), 0))  # nicht als ausgegeben behandelt
            alt = json.loads(json.dumps(w.get_state()))

    def test_empfangsadresse(self):
        offline = self.wallet(suchen=False)
        self.assertEqual(offline.empfangsadresse(), (adresse(0), 0))
        self.assertEqual(offline.get_state()["receive_floor"], 0)
        self.assertEqual(self.w.empfangsadresse(), (adresse(0), 0))
        self.assertEqual(self.w.empfangsadresse(), (adresse(0), 0))
        self.assertEqual(self.w.get_new_receive_address(), adresse(1))
        self.assertEqual(self.w.empfangsadresse(), (adresse(1), 1))
        self.s.zahlung(adresse(1), DOI, 0)
        self.w.get_balance(force_refresh=True)
        self.assertEqual(self.w.empfangsadresse(), (adresse(2), 2))


class Leitung:
    """Socket-Attrappe: beantwortet Zeilen, auf Wunsch rueckwaerts."""

    def __init__(self, antwort, zusatz=b""):
        self.antwort, self.puffer, self.sendungen = antwort, zusatz, 0

    def sendall(self, daten):
        self.sendungen += 1
        zeilen = [json.loads(z) for z in daten.splitlines()]
        for z in reversed(zeilen):
            self.puffer += json.dumps({"id": z["id"], **self.antwort(z)}).encode() + b"\n"

    def recv(self, n):
        if not self.puffer:
            raise TimeoutError("timed out")
        teil, self.puffer = self.puffer[:n], self.puffer[n:]
        return teil

    def close(self):
        pass


class TestClient(unittest.TestCase):
    def client(self, leitung):
        c = ElectrumXClient()
        c._ssl_socket = leitung
        return c

    def test_viele_abfragen_in_einem_rutsch(self):
        def antwort(z):
            h = z["params"][0]
            return {"error": {"code": 2}} if h == "h7" else {"result": h.upper()}
        leitung = Leitung(antwort, b'{"method": "blockchain.headers.subscribe", "params": [{"height": 9}]}\n'
                                   b'{"id": [1], "result": 1}\n')
        c = self.client(leitung)
        hashes = [f"h{i}" for i in range(45)]
        self.assertEqual(c.get_raw_transactions(hashes),
                         [None if h == "h7" else h.upper() for h in hashes])
        self.assertEqual(leitung.sendungen, 3)
        self.assertEqual(c._cached_tip, {"height": 9})
        self.assertEqual((c._erwartet, c._vorab), (set(), {}))
        self.assertEqual(c._call("x", ["a"]), "A")

    def test_einzelne_bytes_halten_nicht_ewig_auf(self):
        c, uhr = self.client(Leitung(lambda z: {"result": 1})), [0.0]

        def tropfen(n):
            uhr[0] += 9
            return b" "
        c._ssl_socket.recv = tropfen
        with mock.patch("src.wallet.electrumx_client.time.monotonic", lambda: uhr[0]), \
                mock.patch.object(c, "_reconnect", return_value=False), self.assertRaises(ConnectionError):
            c._call("x", ["a"])
        self.assertLess(uhr[0], 80)

    def test_abriss_waehrend_der_abfrage(self):
        c = self.client(Leitung(lambda z: {"result": 1}))
        c._ssl_socket.sendall = lambda d: None
        neu = Leitung(lambda z: {"result": z["params"][0]})
        with mock.patch.object(c, "_reconnect", side_effect=lambda: setattr(c, "_ssl_socket", neu) or True):
            self.assertEqual(c.get_raw_transactions(["a", "b"]), ["a", "b"])
        c._ssl_socket.sendall = lambda d: None
        with mock.patch.object(c, "_reconnect", return_value=False), self.assertRaises(ConnectionError):
            c.get_raw_transactions(["a"])

    def test_ablehnung_nach_abriss_ist_kein_beweis(self):
        ablehnung = {"error": {"code": 1, "message": "bad-txns-inputs-missingorspent"}}
        c = self.client(Leitung(lambda z: ablehnung))
        with self.assertRaises(RuntimeError):
            c.broadcast_transaction("00")
        c._ssl_socket.sendall = lambda d: None  # keine Antwort auf den ersten Versuch
        neu = Leitung(lambda z: ablehnung)
        with mock.patch.object(c, "_reconnect", side_effect=lambda: setattr(c, "_ssl_socket", neu) or True), \
                self.assertRaises(ConnectionError):
            c.broadcast_transaction("00")
        self.assertEqual(neu.sendungen, 1)


if __name__ == "__main__":
    unittest.main()
