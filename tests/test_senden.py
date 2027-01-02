# Prueft die Sendewege mit Wegwerf-Schluesseln: Jede Signatur wird mit einer
# zweiten, unabhaengigen Bibliothek nachgerechnet. Offline, es wird nichts gesendet.
# Den DOI-Versand gegen einen echten Knoten prueft tools/regtest_versand.py.
# Ausfuehren:  python -m unittest tests.test_senden -v

import hashlib
import hmac
import json
import secrets
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import rlp
from ecdsa import SECP256k1, VerifyingKey
from ecdsa.util import sigdecode_der
from eth_account import Account
from eth_keys import keys
from web3 import Web3
from web3.providers.base import BaseProvider

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.exchange.xt_client import XTClient
from src.wallet.crypto_utils import base58check_encode, bech32_encode_segwit, hash160
from src.wallet.eth_wallet import EthWallet
from src.wallet.transaction import UTXO, build_transaction
from src.wallet.tron_crypto import tron_address_to_hex
from src.wallet.tron_network import TronClient
from src.wallet.wallet_manager import WalletManager

# Von TronGrid gebaute, nie signierte Transaktionen zwischen oeffentlichen Adressen
TRON_VON = "TNXoiAJ3dct8Fjg4M9fkLFh9S2v9TXc32G"
TRON_AN = "TWd4WrZ9wn84f5x1hZhL4DHvk738ns5jwb"
TRON_USDT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
RAW_TRX = (
    "0a027683220874f9ef4c936bf9d740d0cfc2ebac345a67080112630a2d747970652e676f6f676c6561706973"
    "2e636f6d2f70726f746f636f6c2e5472616e73666572436f6e747261637412320a154189cbcb2372e1c2fbc0"
    "0f24895a406a0c722c89f3121541e28b3cfd4e0e909077821478e9fcb86b84be786e1887ad4b70a392bfebac34")
RAW_USDT = (
    "0a027684220830deadba549f53a64088e7c2ebac345aae01081f12a9010a31747970652e676f6f676c656170"
    "69732e636f6d2f70726f746f636f6c2e54726967676572536d617274436f6e747261637412740a154189cbcb"
    "2372e1c2fbc00f24895a406a0c722c89f3121541a614f803b6fd780986a42c78ec9c7f77e6ded13c2244a905"
    "9cbb000000000000000000000000e28b3cfd4e0e909077821478e9fcb86b84be786e00000000000000000000"
    "0000000000000000000000000000000000000012c4b070a7a2bfebac34900180c2d72f")


def pubkey_of(key: bytes) -> bytes:
    return keys.PrivateKey(key).public_key.to_compressed_bytes()


def dsha(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


class TestDoi(unittest.TestCase):
    def _utxos(self, values):
        utxos, pairs = [], {}
        for i, value in enumerate(values):
            key = secrets.token_bytes(32)
            addr = base58check_encode(0x34, hash160(pubkey_of(key)))
            pairs[addr] = key
            utxos.append(UTXO(secrets.token_hex(32), i, value, addr))
        return utxos, pairs

    def _check_signatures(self, raw: bytes, addresses: dict):
        """Zerlegt die Rohdaten selbst und prueft jede Signatur (SIGHASH_ALL)."""
        pos = 5
        inputs = []
        for _ in range(raw[4]):
            outpoint = raw[pos:pos + 36]
            length = raw[pos + 36]
            inputs.append((outpoint, raw[pos + 37:pos + 37 + length]))
            pos += 37 + length + 4
        rest = raw[pos:]
        for i, (outpoint, script) in enumerate(inputs):
            sig, pub = script[1:1 + script[0]], script[2 + script[0]:]
            self.assertEqual(sig[-1], 1)
            code = b"\x76\xa9\x14" + hash160(pub) + b"\x88\xac"
            self.assertEqual(addresses[outpoint], base58check_encode(0x34, hash160(pub)))
            preimage = raw[:5]
            for j, (other, _) in enumerate(inputs):
                preimage += other + (bytes([len(code)]) + code if i == j else b"\0") + b"\xff" * 4
            digest = dsha(preimage + rest + b"\x01\0\0\0")
            VerifyingKey.from_string(pub, curve=SECP256k1).verify_digest(
                sig[:-1], digest, sigdecode=sigdecode_der)
            _, s = sigdecode_der(sig[:-1], SECP256k1.order)
            self.assertLessEqual(s, SECP256k1.order // 2)

    def test_signatures_amounts_and_fee(self):
        targets = [base58check_encode(0x34, b"\x07" * 20), base58check_encode(0x0D, b"\x07" * 20),
                   bech32_encode_segwit("dc", 0, b"\x07" * 20), bech32_encode_segwit("dc", 0, b"\x07" * 32)]
        for n in range(12):
            utxos, pairs = self._utxos([50_000_000] * 3)
            change = base58check_encode(0x34, b"\x09" * 20)
            tx = build_transaction(utxos, targets[n % 4], 120_000_000, change, pairs)
            raw = tx.serialize()
            self.assertEqual([o.value for o in tx.outputs], [120_000_000, 30_000_000 - tx.fee])
            self.assertEqual([o.address for o in tx.outputs], [targets[n % 4], change])
            # Doichain-Knoten reichen erst ab 100 Satoshi je Byte weiter
            self.assertGreaterEqual(tx.fee, 100 * len(raw))
            self.assertLessEqual(tx.fee, 100 * (len(raw) + 12))
            self._check_signatures(raw, {u.outpoint: u.address for u in utxos})

    def test_wallet_manager_uses_network_fee(self):
        doi = mock.Mock()
        doi.send.return_value = {"status": "broadcast"}
        WalletManager.send(SimpleNamespace(doi=doi, save_state=lambda: None), "DOI", "Nx", 1.0)
        self.assertGreaterEqual(doi.send.call_args.kwargs["fee_per_byte"], 100)


class TestTron(unittest.TestCase):
    def _sign(self, raw_hex, expected):
        key = secrets.token_bytes(32)
        client = TronClient()
        client._post = mock.Mock(return_value={"result": True})
        digest = hashlib.sha256(bytes.fromhex(raw_hex)).digest()
        client.sign_and_broadcast({"txID": digest.hex(), "raw_data_hex": raw_hex}, key, expected)
        path, signed = client._post.call_args.args
        self.assertEqual(path, "/wallet/broadcasttransaction")
        signature = keys.Signature(bytes.fromhex(signed["signature"][0]))
        self.assertEqual(signature.recover_public_key_from_msg_hash(digest), keys.PrivateKey(key).public_key)

    def test_trx_and_usdt(self):
        h = tron_address_to_hex
        trx = {"type": "TransferContract", "owner_address": h(TRON_VON), "to_address": h(TRON_AN),
               "amount": 1234567}
        usdt = {"type": "TriggerSmartContract", "owner_address": h(TRON_VON), "to_address": h(TRON_AN),
                "contract_address": h(TRON_USDT), "amount": 1230000}
        for raw, expected in ((RAW_TRX, trx), (RAW_USDT, usdt)):
            for _ in range(4):
                self._sign(raw, expected)
            for change in ({"amount": expected["amount"] + 1}, {"to_address": h(TRON_VON)}):
                with self.assertRaises(RuntimeError):
                    self._sign(raw, {**expected, **change})


class _Provider(BaseProvider):
    """Ethereum-Knoten als Attrappe, merkt sich die gesendete Transaktion."""

    def make_request(self, method, params):
        if method == "eth_sendRawTransaction":
            self.raw = params[0]
            result = Web3.to_hex(Web3.keccak(hexstr=params[0]))
        else:
            result = {"eth_chainId": "0x1", "eth_gasPrice": hex(10**9), "eth_getBalance": hex(10**18),
                      "eth_getTransactionCount": "0x5", "eth_estimateGas": hex(50000),
                      "eth_call": "0x" + (10**24).to_bytes(32, "big").hex()}[method]
        return {"jsonrpc": "2.0", "id": 1, "result": result}


class TestEthereum(unittest.TestCase):
    def test_eth_and_wdoi(self):
        account = Account.create()
        target = Account.create().address
        wallet = EthWallet()
        wallet._address, wallet._private_key = account.address, account.key.hex()
        provider = _Provider()
        wallet._w3 = Web3(provider)
        with mock.patch.object(EthWallet, "is_connected", True):
            for send, amount in ((wallet.send_eth, 0.0123), (wallet.send_wdoi, 12.5)):
                wallet._versendet.clear()  # jede Sendung fuer sich, sonst folgt Nonce 6
                tx_id = send(target, amount)
                self.assertEqual(tx_id, Web3.to_hex(Web3.keccak(hexstr=provider.raw)))
                gemerkt = wallet._versendet[-1]
                self.assertEqual((gemerkt["hash"], gemerkt["to"], gemerkt["value"]), (tx_id, target, amount))
                self.assertEqual(Account.recover_transaction(provider.raw), account.address)
                nonce, _, _, to, value, data, v, _, _ = rlp.decode(bytes.fromhex(provider.raw[2:]))
                self.assertEqual(nonce, b"\x05")
                self.assertIn(int.from_bytes(v, "big"), (37, 38))  # nur Ethereum-Mainnet
                if send == wallet.send_eth:
                    self.assertEqual((to.hex(), int.from_bytes(value, "big")),
                                     (target[2:].lower(), 12_300_000_000_000_000))
                else:
                    decimals = wallet.network["wdoi_decimals"]
                    self.assertEqual("0x" + to.hex(), wallet.network["wdoi_contract"].lower())
                    self.assertEqual(value, b"")
                    self.assertEqual(data.hex(), "a9059cbb" + target[2:].lower().rjust(64, "0")
                                     + format(125 * 10**(decimals - 1), "064x"))


class TestExchange(unittest.TestCase):
    def test_order_is_signed_as_sent(self):
        client = XTClient("schluessel", "geheim")
        client.session = mock.Mock()
        client.session.post.return_value.json.return_value = {"rc": 0, "result": {"orderId": 7}}
        self.assertEqual(client.place_limit_order("sell", 0.00001, 100.5)["order_id"], "7")
        call = client.session.post.call_args
        body, headers = call.kwargs["data"], dict(call.kwargs["headers"])
        self.assertEqual(call.args[0], "https://sapi.xt.com/v4/order")
        gesendet = json.loads(body)
        self.assertRegex(gesendet.pop("clientOrderId"), r"\A[A-Za-z0-9]{4,22}\Z")  # seit 0.9.15
        self.assertEqual(gesendet, {
            "symbol": "doi_usdt", "side": "SELL", "type": "LIMIT", "timeInForce": "GTC",
            "bizType": "SPOT", "price": "0.00001", "quantity": "100.5"})
        signature = headers.pop("validate-signature")
        text = "&".join(f"{k}={v}" for k, v in sorted(headers.items())) + "#POST#/v4/order#" + body
        self.assertEqual(signature, hmac.new(b"geheim", text.encode(), hashlib.sha256).hexdigest())


if __name__ == "__main__":
    unittest.main(verbosity=2)
