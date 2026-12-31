#!/usr/bin/env python3
"""
Prueft den DOI-Versand gegen einen echten Doichain-Knoten im Regtest.

Startet ein eigenes, leeres Regtest-Netz ohne Verbindung nach aussen, zahlt
an ein Wegwerf-Wallet und sendet von dort mit DoiWallet.send(). Der Knoten
prueft Signaturen, Gebuehr und Format wie im echten Netz. Es wird kein echtes
Wallet geoeffnet und kein echter DOI bewegt.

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
from src.wallet.crypto_utils import address_to_script_pubkey, base58check_encode, bech32_encode_segwit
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
        self.utxos = {}     # (txid, n) -> Skript, Betrag, Hoehe, Coinbase
        self.historie = {}  # Skript -> Eintraege

    def _einlesen(self):
        for hoehe in range(self.hoehe + 1, rpc("getblockcount") + 1):
            for tx in rpc("getblock", rpc("getblockhash", hoehe), 2)["tx"]:
                skripte = {self.utxos.pop((e["txid"], e["vout"]))[0] for e in tx["vin"] if "txid" in e}
                for a in tx["vout"]:
                    s = a["scriptPubKey"]["hex"]
                    skripte.add(s)
                    self.utxos[tx["txid"], a["n"]] = (s, int(a["value"] * 10**8), hoehe, "coinbase" in tx["vin"][0])
                for s in skripte:
                    self.historie.setdefault(s, []).append({"tx_hash": tx["txid"], "height": hoehe})
            self.hoehe = hoehe

    def get_history(self, adresse):
        self._einlesen()
        return self.historie.get(skript(adresse), [])

    def get_utxos(self, adresse):
        self._einlesen()
        return [{"tx_hash": txid, "tx_pos": n, "height": h, "value": wert}
                for (txid, n), (s, wert, h, coinbase) in self.utxos.items()
                if s == skript(adresse) and (not coinbase or self.hoehe - h >= 100)]

    def get_balance(self, adresse):
        return {"confirmed": sum(u["value"] for u in self.get_utxos(adresse)), "unconfirmed": 0}

    def broadcast_transaction(self, raw):
        self.letzte = raw
        return rpc("sendrawtransaction", raw)


def pruefe(name, ok):
    print(("OK      " if ok else "FEHLER  ") + name, flush=True)
    if not ok:
        raise SystemExit(1)


def main():
    knoten = sys.argv[1]
    # --exec: sonst wertet WSL $D vorab aus und der Knoten nimmt ~/.doichain
    start = (f'D=$(mktemp -d); trap "rm -rf $D" EXIT; "{knoten}" -regtest -datadir=$D -server -listen=0 '
             f'-connect=0 -dnsseed=0 -rpcport={RPC_PORT} -rpcuser=regtest -rpcpassword={PASSWORT} '
             f'-printtoconsole=0')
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
        print("Alle Pruefungen bestanden.")
    finally:
        try:
            rpc("stop")
            proc.wait(30)
        except (requests.RequestException, RuntimeError, ValueError, subprocess.TimeoutExpired):
            proc.kill()


if __name__ == "__main__":
    main()
