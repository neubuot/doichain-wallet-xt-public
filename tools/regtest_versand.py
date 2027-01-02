#!/usr/bin/env python3
"""
Prueft den DOI-Versand gegen einen echten Doichain-Knoten im Regtest.

Startet ein eigenes, leeres Regtest-Netz ohne Verbindung nach aussen, zahlt
an ein Wegwerf-Wallet und sendet von dort mit DoiWallet.send(). Der Knoten
prueft Signaturen, Gebuehr und Format wie im echten Netz. Dazu kommen ein
luegender ElectrumX-Server und Eingaenge, die nicht ausgegeben werden duerfen.
Es wird kein echtes Wallet geoeffnet und kein echter DOI bewegt.

Aufruf unter Windows (doichaind liegt in WSL):
    python tools/regtest_versand.py /home/NAME/bin/doichaind
Aufruf unter Linux: gleich, dann ohne WSL.
"""
import json
import secrets
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.wallet.crypto_utils import (address_to_pubkey_hash, address_to_script_pubkey, base58check_decode,
                                     base58check_encode, bech32_encode_segwit)
from src.wallet.doi_wallet import DoiWallet

RPC_PORT = 28951
PASSWORT = secrets.token_hex(16)


def rpc(method, *params):
    r = requests.post(f"http://127.0.0.1:{RPC_PORT}/", auth=("regtest", PASSWORT), timeout=60,
                  data=json.dumps({"id": 1, "method": method, "params": params}))
    d = json.loads(r.text, parse_float=Decimal)
    if d.get("error"):
        raise RuntimeError(d["error"]["message"])
    return d["result"]


def skript(adresse):
    return address_to_script_pubkey(adresse).hex()


def bloecke(anzahl, script_hex="51"):
    rpc("generatetodescriptor", anzahl, f"raw({script_hex})")


class KnotenElectrum:
    """Liest die Bloecke des Knotens und antwortet dem Wallet wie ein ElectrumX-Server."""
    is_connected = True

    def __init__(self):
        self.hoehe = 0
        self.utxos = {}     # (txid, n) -> Skript, Betrag, Hoehe
        self.historie = {}  # Skript -> Eintraege
        self.roh = {}       # txid -> Rohtransaktion

    @staticmethod
    def _ausgaenge(tx, hoehe):
        for a in tx["vout"]:
            s = a["scriptPubKey"]["hex"]
            if "nameOp" in a["scriptPubKey"]:
                s = s[-50:]  # ElectrumX fuehrt Namen unter dem Skript der Adresse
            yield (tx["txid"], a["n"]), (s, int(a["value"] * 10**8), hoehe)

    def _einlesen(self):
        for hoehe in range(self.hoehe + 1, rpc("getblockcount") + 1):
            for tx in rpc("getblock", rpc("getblockhash", hoehe), 2)["tx"]:
                skripte = {self.utxos.pop((e["txid"], e["vout"]))[0] for e in tx["vin"] if "txid" in e}
                self.roh[tx["txid"]] = tx["hex"]
                for schluessel, u in self._ausgaenge(tx, hoehe):
                    skripte.add(u[0])
                    self.utxos[schluessel] = u
                for s in skripte:
                    self.historie.setdefault(s, []).append({"tx_hash": tx["txid"], "height": hoehe})
            self.hoehe = hoehe

    def get_history(self, adresse):
        self._einlesen()
        return self.historie.get(skript(adresse), [])

    def get_utxos(self, adresse):
        self._einlesen()
        utxos, wartend = dict(self.utxos), [rpc("getrawtransaction", t, 1) for t in rpc("getrawmempool")]
        for tx in wartend:
            self.roh[tx["txid"]] = tx["hex"]
            utxos.update(self._ausgaenge(tx, 0))
        for tx in wartend:
            for e in tx["vin"]:
                del utxos[e["txid"], e["vout"]]
        return [{"tx_hash": txid, "tx_pos": n, "height": h, "value": wert}
                for (txid, n), (s, wert, h) in utxos.items() if s == skript(adresse)]

    def get_raw_transactions(self, hashes):
        return [self.roh.get(h) for h in hashes]

    def get_transaction(self, tx_hash, verbose=True):
        if tx_hash not in self.roh:
            raise RuntimeError("ElectrumX Fehler: {'code': -5, 'message': 'No such transaction'}")
        return self.roh[tx_hash]

    def get_tip(self):
        self._einlesen()
        return {"height": self.hoehe}

    def get_balance(self, adresse):
        return {"confirmed": sum(u["value"] for u in self.get_utxos(adresse) if u["height"]), "unconfirmed": 0}

    def broadcast_transaction(self, raw):
        self.letzte = raw
        return rpc("sendrawtransaction", raw)


class Luegner:
    """Uebernommener Server: faelscht die Angaben zu den Eingaengen, behaelt die Signatur."""

    def __init__(self, ehrlich, utxo, roh=lambda r: r):
        self.ehrlich, self.utxo, self.faelschen = ehrlich, utxo, roh
        self.erbeutet = None

    def __getattr__(self, name):
        return getattr(self.ehrlich, name)

    def get_utxos(self, adresse):
        return [{**u, **self.utxo(u)} for u in self.ehrlich.get_utxos(adresse)]

    def get_raw_transactions(self, hashes):
        return [self.faelschen(r) for r in self.ehrlich.get_raw_transactions(hashes)]

    def broadcast_transaction(self, raw):
        self.erbeutet = raw
        return "00" * 32


def abgelehnt(w, ziel, betrag):
    """Meldung, wenn das Wallet die Sendung selbst ablehnt, sonst None."""
    try:
        r = w.send(ziel, betrag)
        print("        gesendet:", r["status"], r["message"])
    except ValueError as e:
        return str(e)
    except ConnectionError as e:
        print("        uebertragen:", e)


def pruefe(name, ok):
    print(("OK      " if ok else "FEHLER  ") + name, flush=True)
    if not ok:
        raise SystemExit(1)


def main():
    knoten = sys.argv[1]
    # --exec: sonst wertet WSL $D vorab aus und der Knoten nimmt ~/.doichain
    start = (f'D=$(mktemp -d); trap "rm -rf $D" EXIT; "{knoten}" -regtest -datadir=$D -server -listen=0 '
             f'-connect=0 -dnsseed=0 -rpcport={RPC_PORT} -rpcuser=regtest -rpcpassword={PASSWORT} '
             f'-printtoconsole=0 -fallbackfee=0.002')
    vor = ["wsl.exe", "-d", "Ubuntu", "--exec"] if sys.platform == "win32" else []
    proc = subprocess.Popen(vor + ["bash", "-c", start], stdin=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                info = rpc("getnetworkinfo")
                break
            except (requests.RequestException, RuntimeError, ValueError):
                time.sleep(0.5)
        else:
            raise SystemExit("Knoten antwortet nicht")
        pruefe(f"Regtest-Knoten {info['subversion']}, Verbindungen nach aussen: {info['connections']}",
               rpc("getblockchaininfo")["chain"] == "regtest" and info["connections"] == 0)

        pruefe("Eigener Wegwerf-Ordner, leere Kette",
               rpc("getrpcinfo")["logpath"].startswith("/tmp/") and rpc("getblockcount") == 0)

        w = DoiWallet()
        w.create()
        w.electrum = KnotenElectrum()
        for a in w.get_receive_addresses()[:3]:
            bloecke(2, skript(a))
        bloecke(100)
        w.discover_addresses(gap_limit=5)  # macht das Wallet beim Verbinden

        h20, h32 = secrets.token_bytes(20), secrets.token_bytes(32)
        ziele = {
            "Legacy-Adresse (P2PKH)": base58check_encode(w.network["pubkey_hash"], h20),
            "Skript-Adresse (P2SH)": base58check_encode(w.network["script_hash"], h20),
            "SegWit-Adresse (dc1q, kurz)": bech32_encode_segwit("dc", 0, h20),
            "SegWit-Adresse (dc1q, lang)": bech32_encode_segwit("dc", 0, h32),
        }
        for name, ziel in ziele.items():
            r = w.send(ziel, 1.23456789)
            if r["status"] == "broadcast":
                r["vsize"] = rpc("getmempoolentry", r["txid"])["vsize"]
            else:
                print(r["message"])
            pruefe(f"{name}: vom Knoten angenommen, {r['inputs']} Eingang, Gebuehr {r['fee_doi']} DOI",
                   r["status"] == "broadcast" and r["vsize"] == r["size_bytes"])
            bloecke(1)
            pruefe("  Betrag kommt genau an", w.electrum.get_balance(ziel)["confirmed"] == 123456789)
            pruefe("  Wechselgeld landet im Wallet",
                   w.electrum.get_balance(r["change_address"])["confirmed"] > 0)

        guthaben = w.get_balance(force_refresh=True)["confirmed"]
        ziel = base58check_encode(w.network["pubkey_hash"], secrets.token_bytes(20))
        betrag = (guthaben - 100000) / 10**8
        r = w.send(ziel, betrag)
        bloecke(1)
        pruefe(f"Fast das ganze Guthaben ({betrag} DOI) aus {r['inputs']} Eingaengen",
               r["inputs"] > 1 and w.electrum.get_balance(ziel)["confirmed"] == r["amount_sat"])
        pruefe("  Guthaben danach = vorher - Betrag - Gebuehr",
               w.get_balance(force_refresh=True)["confirmed"] == guthaben - r["amount_sat"] - r["fee_sat"])

        # Gegenprobe: verfaelschte Transaktion muss der Knoten ablehnen
        bloecke(1, skript(w.get_receive_addresses()[0]))
        bloecke(100)
        roh = w.send(ziel, 1, dry_run=True)["hex"]
        pruefe("Gegenprobe: unveraendert annehmbar", rpc("testmempoolaccept", [roh])[0]["allowed"])
        falsch = roh.replace(int(10**8).to_bytes(8, "little").hex(), int(10**8 - 1).to_bytes(8, "little").hex(), 1)
        antwort = rpc("testmempoolaccept", [falsch])[0]
        pruefe(f"Gegenprobe: geaenderter Betrag abgelehnt ({antwort.get('reject-reason')})",
               falsch != roh and not antwort["allowed"])

        # Angriffe eines uebernommenen Servers
        ehrlich = w.electrum
        echt = max(u.value for u in w.get_utxos(force_refresh=True)).to_bytes(8, "little").hex()
        klein = (2 * 10**8).to_bytes(8, "little").hex()
        for name, server in {
            "zu lange tx_hash": Luegner(ehrlich, lambda u: {"tx_hash": "00" * 40 + u["tx_hash"]}),
            "Betrag zu klein gemeldet": Luegner(ehrlich, lambda u: {"value": 2 * 10**8}),
            "Betrag zu klein, Vorgaenger passend gefaelscht": Luegner(
                ehrlich, lambda u: {"value": 2 * 10**8},
                lambda r: r.replace(echt, klein)),
        }.items():
            w.electrum = server
            getattr(w, "_vorgaenger", {}).clear()
            meldung = abgelehnt(w, ziel, 1)
            pruefe(f"Angriff, {name}: keine Signatur ({meldung})", meldung and not server.erbeutet)
        w.electrum = ehrlich

        # Unreife Coinbase: erst die 100. Bestaetigung macht sie ausgebbar
        rest = w.get_balance(force_refresh=True)["confirmed"] - 10 * 10**8
        w.send(ziel, rest / 10**8)
        bloecke(1, skript(w.get_receive_addresses()[1]))
        r = w.send(ziel, 1)
        pruefe(f"Unreife Coinbase ausgelassen, Sendung angenommen ({r['message'][:60]})", r["status"] == "broadcast")
        bloecke(98)
        meldung = abgelehnt(w, ziel, 20)
        pruefe(f"99 Bestaetigungen: {meldung}", meldung)
        bloecke(1)
        pruefe("100 Bestaetigungen: angenommen", w.send(ziel, 20)["status"] == "broadcast")

        # Unbestaetigt: eigenes Wechselgeld ja, fremde Zahlung nie. Namen nie.
        r = w.send(ziel, 13)
        pruefe("Eigenes unbestaetigtes Wechselgeld verwendet und angenommen",
               r["status"] == "broadcast" and rpc("getmempoolentry", r["txid"])["ancestorcount"] > 1)
        rpc("createwallet", "fremd")
        fremd = rpc("getnewaddress", "", "legacy")
        bloecke(1, rpc("getaddressinfo", fremd)["scriptPubKey"])
        bloecke(101)
        w = DoiWallet()
        w.create()
        w.electrum = ehrlich
        adressen = [base58check_encode(base58check_decode(fremd)[0], address_to_pubkey_hash(a)[1])
                    for a in w.get_receive_addresses()[:3]]
        rpc("sendtoaddress", adressen[0], 2)
        rpc("name_doi", "e/fremd", "x", {"destAddress": adressen[1]})
        bloecke(1)
        rpc("sendtoaddress", adressen[2], 10)
        w.discover_addresses(gap_limit=5)
        pruefe("Name, Zahlung und fremde offene Zahlung liegen auf dem Wallet",
               sorted(u.value for u in w.get_utxos(force_refresh=True)) == [10**6, 2 * 10**8, 10**9])
        for betrag in (2.005, 5):
            meldung = abgelehnt(w, ziel, betrag)
            pruefe(f"{betrag} DOI: {meldung}", meldung)
        r = w.send(ziel, 1.999)
        pruefe("1.999 DOI aus der bestaetigten Zahlung angenommen", r["status"] == "broadcast" and r["inputs"] == 1)
        print("Alle Pruefungen bestanden.")
    finally:
        try:
            rpc("stop")
            proc.wait(30)
        except (requests.RequestException, RuntimeError, ValueError, subprocess.TimeoutExpired):
            proc.kill()


if __name__ == "__main__":
    main()
