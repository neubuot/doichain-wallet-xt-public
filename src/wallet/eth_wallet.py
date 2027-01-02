"""
Ethereum HD-Wallet mit wDOI (ERC-20) Unterstützung
====================================================

Leitet Ethereum-Adressen aus einer BIP-39 Seed-Phrase ab
und ermöglicht ETH- und wDOI-Token-Transfers.

Ableitungspfad: m/44'/60'/0'/0/x (BIP-44 Standard für Ethereum)

Funktionen:
    - ETH-Adressableitung aus Seed
    - ETH-Saldo abfragen
    - wDOI (ERC-20) Saldo abfragen
    - ETH senden
    - wDOI senden (ERC-20 transfer)
    - Gas-Schätzung

Abhängigkeiten:
    pip install web3 eth-account

© 2026 Ottmar Neuburger, WEBanizer AG
"""

import logging
import threading
import time
from contextlib import contextmanager
from typing import Dict, List, Optional, Tuple
from decimal import Decimal

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# Imports mit Fehlerbehandlung
# ──────────────────────────────────────────────

try:
    from web3 import Web3
    from web3.exceptions import ContractLogicError, TransactionNotFound, Web3RPCError
    from web3.middleware import ExtraDataToPOAMiddleware
    from eth_account import Account
    from eth_account.hdaccount import key_from_seed
    # Aktiviere HD-Wallet-Support (BIP-44 Ableitung)
    Account.enable_unaudited_hdwallet_features()
    HAS_WEB3 = True
except ImportError:
    HAS_WEB3 = False
    logger.warning("web3 nicht installiert. pip install web3 eth-account")

from .eth_network import ETH_MAINNET, ERC20_ABI, WDOI_CONTRACT
from .bip39_wordlist import get_mnemonic
from .fehler import VersandUnklar
from .tron_network import nicht_uebertragen

# Obergrenzen der Netzwerkgebuehr je Sendung (Wei)
GEBUEHR_HOCH = 5 * 10**15    # ab 0,005 ETH ausdruecklich nachfragen
GEBUEHR_MAX = 2 * 10**16     # 0,02 ETH ohne ausdrueckliche Zustimmung
GEBUEHR_IMMER_MAX = 10**17   # 0,1 ETH, auch mit Zustimmung

# Von der Nonce bis zum Uebertragen darf nur eine Sendung laufen
_SENDESPERRE = threading.Lock()
# Eigene Sendungen je Adresse, sie ueberdauern Sperren und erneutes Oeffnen des Wallets
_SENDUNGEN: Dict[str, List[Dict]] = {}


# ──────────────────────────────────────────────
# Hilfsfunktionen
# ──────────────────────────────────────────────

def wei_to_eth(wei: int) -> float:
    """Konvertiert Wei zu ETH."""
    return wei / 10**18


def eth_to_wei(eth: float) -> int:
    """Konvertiert ETH zu Wei."""
    return int(Decimal(str(eth)) * Decimal(10**18))


def raw_to_wdoi(raw: int, decimals: int = 18) -> float:
    """Konvertiert rohen wDOI-Betrag (18 Dezimalstellen) in wDOI."""
    return raw / 10**decimals


def wdoi_to_raw(amount: float, decimals: int = 18) -> int:
    """Konvertiert wDOI in rohen Betrag."""
    return int(Decimal(str(amount)) * Decimal(10**decimals))


def validate_eth_address(address: str) -> bool:
    """Prüft ob eine Ethereum-Adresse gültig ist."""
    if not HAS_WEB3:
        return (
            isinstance(address, str)
            and address.startswith("0x")
            and len(address) == 42
        )
    return Web3.is_address(address)


def empfaenger_gesperrt(address: str) -> Optional[str]:
    """Grund, warum an diese Adresse nie gesendet wird, sonst None (ohne Netz)."""
    ziel = str(address or "").strip().lower()
    ziel = ziel[2:] if ziel.startswith("0x") else ziel
    if ziel == "0" * 40:
        return "Das ist die Nulladresse. Dorthin Gesendetes ist für immer verloren."
    if ziel == WDOI_CONTRACT[2:].lower():
        return ("Das ist die Adresse des wDOI-Vertrags, kein Empfänger. "
                "Dorthin Gesendetes ist für immer verloren.")
    return None


@contextmanager
def _netzfehler():
    """Vor dem Uebertragen: Fehler von web3 und requests einheitlich als ConnectionError."""
    try:
        yield
    except (ValueError, ConnectionError, RuntimeError):
        raise
    except Exception as e:
        raise ConnectionError(f"Ethereum-Knoten nicht erreichbar, nichts gesendet: {e}") from e


def _sendefehler(e: Exception) -> str:
    """Ordnet einen Fehler beim Uebertragen ein: "bekannt", "abgelehnt" oder "unklar"."""
    if nicht_uebertragen(e):
        return "abgelehnt"
    if not isinstance(e, Web3RPCError):
        return "unklar"
    text = str(e.message).lower()
    if any(w in text for w in ("already known", "alreadyknown", "already in mempool",
                               "already imported")):
        return "bekannt"
    fehler = (e.rpc_response or {}).get("error") or {}
    if fehler.get("code") in (-32603, -32002) or any(
            w in text for w in ("time", "deadline", "internal", "upstream", "gateway", "unavailable")):
        return "unklar"
    return "abgelehnt"


def _oeffentlich(tx: Dict) -> Dict:
    """Kopie fuer Liste und Export, ohne interne Felder wie die signierten Bytes."""
    return {k: v for k, v in tx.items() if not k.startswith("_")}


# ──────────────────────────────────────────────
# Ethereum Wallet
# ──────────────────────────────────────────────

class EthWallet:
    """
    Ethereum HD-Wallet mit wDOI (ERC-20) Unterstützung.

    Leitet Adressen aus einer BIP-39 Seed-Phrase ab und
    kommuniziert mit der Ethereum-Blockchain über Web3 RPC.

    Verwendung:
        wallet = EthWallet()
        wallet.from_mnemonic("word1 word2 ... word24")
        balance = wallet.get_eth_balance()
        wdoi = wallet.get_wdoi_balance()
    """

    def __init__(self, network: dict = None, rpc_url: str = None):
        """
        Initialisiert das Ethereum Wallet.

        Args:
            network: Netzwerk-Konfiguration (default: ETH_MAINNET)
            rpc_url: Optionaler benutzerdefinierter RPC-URL
        """
        self.network = network or ETH_MAINNET
        self._w3: Optional[Web3] = None
        self._rpc_url: Optional[str] = rpc_url
        self._address: Optional[str] = None
        self._private_key: Optional[str] = None
        self._all_addresses: List[Dict] = []
        self._connected = False
        self._versendet: List[Dict] = []  # eigene Sendungen dieser Sitzung
        self.letzter_block = 0  # Blockhoehe laut letzter Transaktionsliste

    # ──────────────────────────────────────
    # Verbindung
    # ──────────────────────────────────────

    def connect(self, rpc_url: str = None) -> bool:
        """
        Stellt eine Verbindung zum Ethereum-Netzwerk her.

        Args:
            rpc_url: Optionaler RPC-URL (überschreibt Konfiguration)

        Returns:
            True bei erfolgreicher Verbindung
        """
        if not HAS_WEB3:
            logger.error("web3 nicht verfügbar")
            return False

        urls_to_try = []
        if rpc_url:
            urls_to_try.append(rpc_url)
        if self._rpc_url:
            urls_to_try.append(self._rpc_url)
        urls_to_try.extend(self.network.get("rpc_urls", []))

        for url in urls_to_try:
            try:
                w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": 10}))
                w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
                # Sendungen wiederholt nur _uebertragen(), dort wird die Antwort gedeutet
                wiederholung = w3.provider.exception_retry_configuration
                wiederholung.method_allowlist = [
                    m for m in wiederholung.method_allowlist if m != "eth_sendRawTransaction"]
                if w3.is_connected():
                    self._w3 = w3
                    self._rpc_url = url
                    self._connected = True
                    chain_id = w3.eth.chain_id
                    block = w3.eth.block_number
                    logger.info(f"Verbunden mit {url} (Chain-ID: {chain_id}, Block: {block})")
                    return True
            except Exception as e:
                logger.debug(f"Verbindung zu {url} fehlgeschlagen: {e}")
                continue

        logger.error("Konnte keine Verbindung zu Ethereum herstellen")
        return False

    @property
    def is_connected(self) -> bool:
        """Prüft ob eine aktive Verbindung besteht."""
        if self._w3 is None:
            return False
        try:
            return self._w3.is_connected()
        except Exception:
            return False

    # ──────────────────────────────────────
    # Wallet-Erstellung / Ableitung
    # ──────────────────────────────────────

    @staticmethod
    def _account_from_mnemonic(mnemonic: str, path: str):
        """
        BIP-39/BIP-44-Ableitung ohne Dateizugriff (v0.9.8).

        Account.from_mnemonic() aus eth_account laedt bei jedem Aufruf die
        Wortlisten aller Sprachen von der Festplatte (detect_language). Im
        Onefile-Build liegen diese im temporaeren Entpackverzeichnis und
        koennen waehrend der Laufzeit verschwinden. Ausserdem enthaelt die
        Fehlermeldung von eth_account >= 0.13 die Seed-Woerter im Klartext.

        Hier wird der Seed deshalb mit der eingebetteten Wortliste erzeugt
        (identische BIP-39-Semantik: NFKD + PBKDF2-HMAC-SHA512) und der
        Schluessel mit eth_account's eigener BIP-32-Implementierung
        (key_from_seed) abgeleitet. Ergebnis ist bitidentisch zu
        Account.from_mnemonic(mnemonic, account_path=path), siehe
        tests/test_regressions.py::TestEthDerivation.

        Hinweis: Wie bisher wird fuer ETH KEINE BIP-39-Passphrase verwendet
        (Kompatibilitaet zu bestehenden Wallets).
        """
        mnemo = get_mnemonic()
        if not mnemo.check(mnemonic):
            raise ValueError(
                "ETH-Adressableitung fehlgeschlagen: Seed-Phrase ungültig"
            )
        try:
            seed = mnemo.to_seed(mnemonic, passphrase="")
            private_key = key_from_seed(seed, path)
            return Account.from_key(private_key)
        except Exception as e:
            # Kein str(e) durchreichen: koennte Geheimnisse enthalten.
            raise ValueError(
                "ETH-Adressableitung fehlgeschlagen "
                f"(eth-account-Fehler: {type(e).__name__})"
            ) from e

    def from_mnemonic(self, mnemonic: str, account_index: int = 0) -> str:
        """
        Leitet die Ethereum-Adresse aus einer BIP-39 Seed-Phrase ab.

        Verwendet eth-account's eingebauten HD-Wallet-Support (BIP-44).
        Ableitungspfad: m/44'/60'/0'/0/{account_index}

        Args:
            mnemonic: BIP-39 Seed-Phrase (12/24 Wörter)
            account_index: Adress-Index (default: 0)

        Returns:
            Ethereum-Adresse (0x...)
        """
        if not HAS_WEB3:
            raise RuntimeError("web3/eth-account nicht installiert: pip install web3 eth-account")

        path = f"m/44'/60'/0'/0/{account_index}"

        # WICHTIG: Kein manueller BIP-32-Fallback! Ein früherer Fallback
        # hat bei beliebigen Fehlern (z.B. ungültiger Mnemonic) FALSCHE
        # Adressen abgeleitet – dorthin gesendete Coins wären verloren.
        # Fehler werden stattdessen mit klarer Meldung weitergereicht.
        acct = self._account_from_mnemonic(mnemonic, path)

        self._private_key = acct.key.hex()
        if self._private_key.startswith("0x"):
            self._private_key = self._private_key[2:]
        self._address = acct.address
        self._versendet = _SENDUNGEN.setdefault(self._address, [])

        logger.info(f"ETH-Adresse abgeleitet: {self._address}")
        return self._address

    def derive_addresses(self, mnemonic: str, count: int = 5) -> List[Dict]:
        """
        Leitet mehrere Ethereum-Adressen ab.

        Args:
            mnemonic: BIP-39 Seed-Phrase
            count: Anzahl der Adressen

        Returns:
            Liste von {index, address, path}
        """
        if not HAS_WEB3:
            raise RuntimeError("web3/eth-account nicht installiert")

        addresses = []
        for i in range(count):
            path = f"m/44'/60'/0'/0/{i}"
            acct = self._account_from_mnemonic(mnemonic, path)
            addresses.append({
                "index": i,
                "address": acct.address,
                "path": path,
            })

        self._all_addresses = addresses
        return addresses

    @property
    def address(self) -> Optional[str]:
        """Gibt die primäre Ethereum-Adresse zurück."""
        return self._address

    @property
    def private_key(self) -> Optional[str]:
        """Gibt den Private Key zurück (Hex ohne 0x-Prefix)."""
        return self._private_key

    # ──────────────────────────────────────
    # Balance-Abfragen
    # ──────────────────────────────────────

    def get_eth_balance(self, address: str = None) -> float:
        """
        Fragt den ETH-Saldo einer Adresse ab.

        Args:
            address: Ethereum-Adresse (default: eigene Adresse)

        Returns:
            Saldo in ETH
        """
        if not self.is_connected:
            if not self.connect():
                raise ConnectionError("Keine Verbindung zu Ethereum")

        addr = address or self._address
        if not addr:
            raise ValueError("Keine Adresse angegeben")

        addr = Web3.to_checksum_address(addr)
        balance_wei = self._w3.eth.get_balance(addr)
        return wei_to_eth(balance_wei)

    def get_wdoi_balance(self, address: str = None) -> float:
        """
        Fragt den wDOI (ERC-20) Saldo einer Adresse ab.

        Args:
            address: Ethereum-Adresse (default: eigene Adresse)

        Returns:
            Saldo in wDOI
        """
        if not self.is_connected:
            if not self.connect():
                raise ConnectionError("Keine Verbindung zu Ethereum")

        addr = address or self._address
        if not addr:
            raise ValueError("Keine Adresse angegeben")

        contract_addr = self.network.get("wdoi_contract")
        if not contract_addr:
            logger.warning("Kein wDOI-Contract konfiguriert")
            return 0.0

        addr = Web3.to_checksum_address(addr)
        contract_addr = Web3.to_checksum_address(contract_addr)
        decimals = self.network.get("wdoi_decimals", 18)

        contract = self._w3.eth.contract(address=contract_addr, abi=ERC20_ABI)
        raw_balance = contract.functions.balanceOf(addr).call()
        return raw_to_wdoi(raw_balance, decimals)

    def get_all_balances(self, address: str = None) -> Dict[str, float]:
        """
        Fragt ETH- und wDOI-Saldo ab.

        Returns:
            {"ETH": float, "wDOI": float}
        """
        result = {"ETH": 0.0, "wDOI": 0.0}
        try:
            result["ETH"] = self.get_eth_balance(address)
        except Exception as e:
            logger.error(f"ETH-Saldo Fehler: {e}")
        try:
            result["wDOI"] = self.get_wdoi_balance(address)
        except Exception as e:
            logger.error(f"wDOI-Saldo Fehler: {e}")
        return result

    # ──────────────────────────────────────
    # Gas-Schätzung
    # ──────────────────────────────────────

    def estimate_gas_price(self) -> Dict[str, float]:
        """
        Schätzt aktuelle Gas-Preise.

        Returns:
            {"gas_price_gwei": float, "eth_transfer_cost_eth": float,
             "erc20_transfer_cost_eth": float}
        """
        if not self.is_connected:
            if not self.connect():
                raise ConnectionError("Keine Verbindung zu Ethereum")

        gas_price = self._w3.eth.gas_price
        gas_price_gwei = gas_price / 10**9

        eth_gas = 21_000
        erc20_gas = 65_000

        return {
            "gas_price_gwei": gas_price_gwei,
            "gas_price_wei": gas_price,
            "eth_transfer_gas": eth_gas,
            "erc20_transfer_gas": erc20_gas,
            "eth_transfer_cost_eth": wei_to_eth(gas_price * eth_gas),
            "erc20_transfer_cost_eth": wei_to_eth(gas_price * erc20_gas),
        }

    # ──────────────────────────────────────
    # Senden (ETH und wDOI)
    # ──────────────────────────────────────

    def versand_vorbereiten(self, symbol: str, to_address: str, amount: float) -> Dict:
        """
        Prueft eine Sendung und rechnet die Gebuehr aus, signiert und sendet nichts.

        Returns:
            {"gebuehr": float, "waehrung": "ETH", "geschaetzt": True, "hoch": bool, "hinweise": [str]}

        Raises:
            ValueError: Empfaenger gesperrt, zu wenig Guthaben oder Gebuehr ueber 0,1 ETH
            VersandUnklar: Dieselbe Sendung ist noch ungeklaert
        """
        symbol = "wDOI" if symbol.upper() == "WDOI" else symbol.upper()
        an, roh = self._eingabe(symbol, to_address, amount)
        with _SENDESPERRE, _netzfehler():
            w3 = self._knoten()
            offen = self._ungeklaert(w3, symbol, an, roh)
            if offen:
                if not offen["block"] and not self._im_netz(w3, offen["hash"]):
                    raise VersandUnklar(offen["hash"], symbol, "noch ungeklärt")
                offen["_unklar"] = False
            tx = self._entwurf(w3, symbol, an, roh, wei_to_eth(GEBUEHR_IMMER_MAX))
            hinweise = [
                f"Dieselbe Sendung wurde bereits übertragen ({t['hash']}). "
                "Das wäre eine zweite Zahlung."
                for t in self._gleiche(symbol, an, roh) if not t.get("fehlschlag")]
            hinweise += [
                f"Ihre frühere Sendung über {t['value']:.8f} {t['symbol']} an {t['to']} ist noch nicht "
                f"im Netz ({t['hash']}). Sie wird zuerst noch einmal übertragen, beide Beträge gehen "
                "dann hinaus."
                for t in self._nachzusenden(w3)]
            try:
                code = bytes(w3.eth.get_code(an))
            except Exception as e:
                logger.debug("Empfaenger nicht pruefbar: %s", e)
                code = b""
            if code and not code.startswith(b"\xef\x01\x00"):  # EIP-7702: gewoehnliches Konto
                hinweise.append("Der Empfänger ist ein Vertrag, kein gewöhnliches Konto. "
                                "Bitte nur senden, wenn er Einzahlungen annimmt.")
        gebuehr = tx["gas"] * tx["gasPrice"]
        return {"gebuehr": wei_to_eth(gebuehr), "waehrung": "ETH", "geschaetzt": True,
                "hoch": gebuehr >= GEBUEHR_HOCH, "hinweise": hinweise}

    def send_eth(self, to_address: str, amount_eth: float, max_gebuehr: float = None) -> str:
        """
        Sendet ETH an eine Adresse.

        Args:
            to_address: Empfänger-Adresse
            amount_eth: Betrag in ETH
            max_gebuehr: Höchste zugestimmte Gebühr in ETH (ohne Angabe 0,02)

        Returns:
            Transaktions-Hash (0x...)

        Raises:
            ValueError, ConnectionError: Nichts uebertragen
            RuntimeError: Vom Knoten abgelehnt
            VersandUnklar: Uebertragen, aber ohne Bestaetigung
        """
        return self._senden("ETH", to_address, amount_eth, max_gebuehr)

    def send_wdoi(self, to_address: str, amount: float, max_gebuehr: float = None) -> str:
        """Sendet wDOI (ERC-20), Parameter und Fehler wie send_eth()."""
        return self._senden("wDOI", to_address, amount, max_gebuehr)

    def erneut_uebertragen(self, tx_hash: str) -> str:
        """
        Uebertraegt eine ungeklaerte Sendung unveraendert noch einmal. Dieselben
        signierten Bytes koennen nur einmal ausgefuehrt werden.
        """
        with _SENDESPERRE, _netzfehler():
            tx = next((t for t in self._versendet if t["hash"] == tx_hash and t.get("_roh")), None)
            if tx is None:
                raise ValueError("Diese Sendung ist nicht mehr bekannt")
            if tx.get("fehlschlag"):
                raise ValueError(tx["fehlschlag"])
            return self._erneut(self._knoten(), tx)

    def _senden(self, symbol: str, to_address: str, amount: float, max_gebuehr: Optional[float]) -> str:
        if not self._private_key:
            raise ValueError("Kein Private Key geladen")
        an, roh = self._eingabe(symbol, to_address, amount)
        with _SENDESPERRE, _netzfehler():
            w3 = self._knoten()
            offen = self._ungeklaert(w3, symbol, an, roh)
            if offen:
                return self._erneut(w3, offen)
            tx = self._entwurf(w3, symbol, an, roh, max_gebuehr)
            tx["nonce"] = self._naechste_nonce(w3)
            signed = w3.eth.account.sign_transaction(tx, self._private_key)
            # Vor dem Uebertragen merken: Die Antwort kann verloren gehen
            eintrag = self._versand_merken(
                symbol, Web3.to_hex(signed.hash), an, self._als_betrag(symbol, roh), tx["nonce"],
                signed.raw_transaction, roh)
            self._uebertragen(w3, eintrag, neu=True)
            eintrag["_unklar"] = False
        logger.info(f"{symbol} gesendet: {amount} {symbol} -> {an}, TX: {eintrag['hash']}")
        return eintrag["hash"]

    def _knoten(self):
        """Feste Web3-Instanz fuer eine Sendung, auch wenn nebenher neu verbunden wird."""
        if not self.is_connected and not self.connect():
            raise ConnectionError("Keine Verbindung zu Ethereum")
        return self._w3

    def _als_betrag(self, symbol: str, roh: int) -> float:
        return wei_to_eth(roh) if symbol == "ETH" else raw_to_wdoi(roh, self.network.get("wdoi_decimals", 18))

    def _eingabe(self, symbol: str, to_address: str, amount: float) -> Tuple[str, int]:
        """Prueft Empfaenger und Betrag ohne Netz, gibt Adresse und Rohbetrag zurueck."""
        if symbol not in ("ETH", "wDOI"):
            raise ValueError(f"Unbekannte Währung: {symbol}")
        if symbol == "wDOI" and not self.network.get("wdoi_contract"):
            raise ValueError("Kein wDOI-Contract konfiguriert")
        if not self._address:
            raise ValueError("Keine Adresse geladen")
        if not validate_eth_address(to_address):
            raise ValueError(f"Ungültige ETH-Adresse: {to_address}")
        gesperrt = empfaenger_gesperrt(to_address)
        if gesperrt:
            raise ValueError(gesperrt)
        roh = (eth_to_wei(amount) if symbol == "ETH"
               else wdoi_to_raw(amount, self.network.get("wdoi_decimals", 18)))
        if roh <= 0:
            raise ValueError(f"Ungültiger Betrag: {amount} {symbol}")
        return Web3.to_checksum_address(to_address), roh

    def _entwurf(self, w3, symbol: str, an: str, roh: int, max_gebuehr: Optional[float]) -> Dict:
        """Transaktion ohne Nonce. Prueft Gebuehr und Guthaben, signiert nichts."""
        von = Web3.to_checksum_address(self._address)
        if symbol == "ETH":
            tx, gas = {"to": an, "value": roh}, 21_000
        else:
            vertrag = w3.eth.contract(
                address=Web3.to_checksum_address(self.network["wdoi_contract"]), abi=ERC20_ABI)
            guthaben = vertrag.functions.balanceOf(von).call()
            if guthaben < roh:
                raise ValueError(
                    f"Unzureichender wDOI-Saldo! "
                    f"Benötigt: {self._als_betrag(symbol, roh):.6f} wDOI, "
                    f"Vorhanden: {self._als_betrag(symbol, guthaben):.6f} wDOI"
                )
            tx, gas = {"to": vertrag.address, "value": 0,
                       "data": vertrag.encode_abi("transfer", args=[an, roh])}, 80_000
        try:
            geschaetzt = w3.eth.estimate_gas({"from": von, **tx})
            # 21.000 ist der feste Preis an gewoehnliche Konten, sonst 20 Prozent Reserve
            gas = geschaetzt if geschaetzt == 21_000 else int(geschaetzt * 1.2)
        except ContractLogicError as e:
            raise ValueError(f"Die Sendung würde scheitern, der Vertrag lehnt sie ab: {e}") from e
        except Exception as e:
            logger.debug("Gas nicht schaetzbar: %s", e)
        gas_preis = w3.eth.gas_price
        gebuehr = gas * gas_preis
        self._gebuehr_pruefen(gebuehr, max_gebuehr)

        guthaben, gesamt = w3.eth.get_balance(von), tx["value"] + gebuehr
        if guthaben < gesamt:
            raise ValueError(
                f"Unzureichender ETH-Saldo! "
                f"Benötigt: {wei_to_eth(gesamt):.6f} ETH "
                f"(inkl. ~{wei_to_eth(gebuehr):.6f} ETH Gas), "
                f"Vorhanden: {wei_to_eth(guthaben):.6f} ETH"
            )
        return {**tx, "gas": gas, "gasPrice": gas_preis, "chainId": self.network["chain_id"]}

    @staticmethod
    def _gebuehr_pruefen(gebuehr: int, max_gebuehr: Optional[float]):
        """Der Gaspreis kommt vom Server, deshalb gilt immer eine feste Obergrenze."""
        eth = wei_to_eth(gebuehr)
        if gebuehr > (GEBUEHR_MAX if max_gebuehr is None else GEBUEHR_IMMER_MAX):
            raise ValueError(f"Die Netzwerkgebühr wäre mit {eth:.6f} ETH ungewöhnlich hoch. "
                             "Nichts gesendet, bitte später noch einmal versuchen.")
        if max_gebuehr is not None and eth > float(max_gebuehr):
            raise ValueError(f"Die Gebühr ist gestiegen, auf {eth:.6f} ETH. "
                             "Nichts gesendet, bitte neu bestätigen.")

    def _gleiche(self, symbol: str, an: str, roh: int) -> List[Dict]:
        """Eigene Sendungen mit gleicher Waehrung, gleichem Empfaenger und Betrag."""
        return [t for t in self._versendet
                if (t["symbol"], t["to"], t["_betrag"]) == (symbol, an, roh)]

    def _ungeklaert(self, w3, symbol: str, an: str, roh: int) -> Optional[Dict]:
        """Dieselbe Sendung, falls sie ohne Bestaetigung blieb und nicht gescheitert ist."""
        for tx in self._gleiche(symbol, an, roh):
            if tx["_unklar"]:
                self._versand_pruefen([tx], w3.eth)
                if not tx.get("fehlschlag"):
                    return tx
        return None

    @staticmethod
    def _im_netz(w3, tx_hash: str) -> bool:
        """Kennt der Knoten die Transaktion (wartend oder im Block)?"""
        try:
            return bool(w3.eth.get_transaction(tx_hash))
        except Exception as e:
            logger.debug("Sendung %s nicht gefunden: %s", tx_hash, e)
            return False

    def _nachzusenden(self, w3) -> List[Dict]:
        """Wartende eigene Sendungen, die das Netz nicht (mehr) kennt."""
        wartend = [t for t in self._versendet if not t["block"] and not t.get("fehlschlag")]
        if not wartend:
            return []
        bestaetigt = w3.eth.get_transaction_count(Web3.to_checksum_address(self._address), "latest")
        return [t for t in wartend if t["nonce"] >= bestaetigt and not self._im_netz(w3, t["hash"])]

    def _naechste_nonce(self, w3) -> int:
        """
        Naechste Nummer hinter allen eigenen Sendungen. Der Knoten zaehlt wartende
        nicht immer mit, eine doppelte Nummer wuerde die vorige Zahlung ersetzen.

        Kennt das Netz eine wartende eigene Sendung nicht mehr, wird sie unveraendert
        neu uebertragen: Hinter einer Luecke bliebe die neue Sendung haengen.
        """
        von = Web3.to_checksum_address(self._address)
        for tx in self._nachzusenden(w3):
            try:
                self._uebertragen(w3, tx)
            except VersandUnklar as e:
                raise ConnectionError(
                    f"Ihre frühere Sendung über {tx['value']:.8f} {tx['symbol']} ({tx['hash']}) nimmt das "
                    "Ethereum-Netz gerade nicht an, meist weil die Gebühren gestiegen sind. Neue Sendungen "
                    "müssen so lange warten. Die neue wurde nicht übertragen, bitte später noch einmal "
                    "versuchen.") from e
        return max([w3.eth.get_transaction_count(von, "pending"), w3.eth.get_transaction_count(von, "latest")]
                   + [tx["nonce"] + 1 for tx in self._versendet])

    def _erneut(self, w3, tx: Dict) -> str:
        """Schliesst eine ungeklaerte Sendung ab, mit denselben Bytes statt einer zweiten Zahlung."""
        if not tx["block"] and not self._im_netz(w3, tx["hash"]):
            self._uebertragen(w3, tx)
        tx["_unklar"] = False
        return tx["hash"]

    def _uebertragen(self, w3, tx: Dict, neu: bool = False):
        """
        Uebertraegt die gemerkten Bytes, ohne Antwort ein zweites Mal.

        Nur beim ersten Versuch einer neuen Sendung heisst eine Ablehnung sicher, dass
        nichts unterwegs ist. Danach kann der fruehere Versuch angekommen sein.
        """
        for versuch in (1, 2):
            try:
                w3.eth.send_raw_transaction(tx["_roh"])
                return
            except Exception as e:
                art, fehler = _sendefehler(e), e
            # Auch "nonce too low" kann die eigene, schon ausgefuehrte Sendung meinen
            if art == "bekannt" or (isinstance(fehler, Web3RPCError) and self._im_netz(w3, tx["hash"])):
                return
            if art == "abgelehnt" and neu and versuch == 1:
                self._versendet.remove(tx)
                if isinstance(fehler, Web3RPCError):
                    raise RuntimeError(f"Der Ethereum-Knoten hat die Sendung abgelehnt: {fehler.message}") from fehler
                raise ConnectionError(f"Ethereum-Knoten nicht erreichbar, nichts gesendet: {fehler}") from fehler
        logger.warning("Sendung ohne Bestaetigung: %s (%s)", tx["hash"], fehler)
        raise VersandUnklar(tx["hash"], tx["symbol"], str(fehler)) from fehler

    # ──────────────────────────────────────
    # Transaktions-Info
    # ──────────────────────────────────────

    def get_transaction(self, tx_hash: str) -> Optional[Dict]:
        """Ruft Details einer Transaktion ab."""
        if not self.is_connected:
            return None
        try:
            tx = self._w3.eth.get_transaction(tx_hash)
            receipt = self._w3.eth.get_transaction_receipt(tx_hash)
            return {
                "hash": tx_hash,
                "from": tx["from"],
                "to": tx["to"],
                "value_eth": wei_to_eth(tx["value"]),
                "gas_used": receipt["gasUsed"] if receipt else None,
                "status": receipt["status"] if receipt else None,
                "block": receipt["blockNumber"] if receipt else None,
            }
        except Exception as e:
            logger.error(f"TX-Abfrage Fehler: {e}")
            return None

    def get_explorer_url(self, tx_hash: str) -> str:
        """Gibt den Explorer-Link für eine Transaktion zurück."""
        explorer = self.network.get("explorer", "https://etherscan.io")
        return f"{explorer}/tx/{tx_hash}"

    def get_address_explorer_url(self, address: str = None) -> str:
        """Gibt den Explorer-Link für eine Adresse zurück."""
        addr = address or self._address
        explorer = self.network.get("explorer", "https://etherscan.io")
        return f"{explorer}/address/{addr}"

    # ──────────────────────────────────────
    # Token-Info
    # ──────────────────────────────────────

    def get_wdoi_info(self) -> Optional[Dict]:
        """Ruft Informationen über den wDOI-Token ab."""
        if not self.is_connected:
            if not self.connect():
                return None

        contract_addr = self.network.get("wdoi_contract")
        if not contract_addr:
            return None

        try:
            contract_addr = Web3.to_checksum_address(contract_addr)
            contract = self._w3.eth.contract(address=contract_addr, abi=ERC20_ABI)

            name = contract.functions.name().call()
            symbol = contract.functions.symbol().call()
            decimals = contract.functions.decimals().call()
            total_supply_raw = contract.functions.totalSupply().call()
            total_supply = total_supply_raw / 10**decimals

            return {
                "name": name,
                "symbol": symbol,
                "decimals": decimals,
                "total_supply": total_supply,
                "contract": contract_addr,
            }
        except Exception as e:
            logger.error(f"wDOI-Info Fehler: {e}")
            return None

    # ──────────────────────────────────────
    # Transaktions-History (Routescan, Etherscan-kompatibel, ohne API-Key)
    # ──────────────────────────────────────
    #
    # Blockscout weist Programme per Bot-Pruefung ab (HTTP 403), Etherscan V1
    # ist abgeschaltet, und freie RPC-Knoten liefern Event-Logs nur fuer
    # wenige Bloecke. Der fruehere RPC-Notbehelf lief deshalb minutenlang
    # ergebnislos und hielt die gesamte Transaktionsliste auf.
    #
    # Vor Routescan liegt ein Zwischenspeicher (Cloudflare), der dieselbe Anfrage
    # lange unveraendert beantwortet (gemessen: 49 Minuten, 02.01.2027). Neue
    # Buchungen fehlten so lange. Kopfzeilen wie "no-cache" wirken nicht, deshalb
    # bekommt jede Anfrage einen eindeutigen Zusatz ("_").

    HISTORY_PAGE_SIZE = 1000
    HISTORY_MAX_PAGES = 10
    HISTORY_TIMEOUT = (5, 15)  # Verbindungsaufbau, Antwort (Sekunden)

    def _account_history(self, action: str, address: str, limit: Optional[int],
                         **extra) -> List[Dict]:
        """
        Laedt Konto-Eintraege seitenweise (neueste zuerst).

        Raises:
            ConnectionError: Abruf fehlgeschlagen. Ein Fehler darf nie wie
                "keine Transaktionen" aussehen.
        """
        import requests

        url = (f"https://api.routescan.io/v2/network/mainnet/evm/"
               f"{self.network['chain_id']}/etherscan/api")
        page_size = self.HISTORY_PAGE_SIZE if limit is None else min(limit, self.HISTORY_PAGE_SIZE)
        items: List[Dict] = []
        for page in range(1, self.HISTORY_MAX_PAGES + 1):
            params = {"module": "account", "action": action, "address": address,
                      "page": page, "offset": page_size, "sort": "desc", **extra,
                      "_": time.time_ns()}
            try:
                resp = requests.get(url, params=params, timeout=self.HISTORY_TIMEOUT,
                                    headers={"User-Agent": "DOI-Wallet-iX"})
                resp.raise_for_status()
                data = resp.json()
            except (requests.exceptions.RequestException, ValueError) as e:
                raise ConnectionError(f"Ethereum-History nicht abrufbar: {e}") from e

            rows = data.get("result") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                raise ConnectionError(f"Ethereum-History nicht abrufbar: {str(rows)[:120]}")
            items.extend(rows)
            self.letzter_block = max([self.letzter_block] + [
                int(r.get("blockNumber") or 0) + int(r.get("confirmations") or 0) for r in rows])
            if len(rows) < page_size or (limit is not None and len(items) >= limit):
                return items if limit is None else items[:limit]
        # Nur bei limit=None erreichbar: Teilliste nicht als vollstaendig ausgeben
        raise ConnectionError(f"Ethereum-History hat mehr als {len(items)} Eintraege")

    # Eigene Sendungen dieser Sitzung: Routescan kennt eine Transaktion erst,
    # wenn sie in einem Block steht. Bis dahin zeigt sie das Wallet selbst an.

    VERWORFEN_NACH = 300  # Sekunden, vorher gilt eine Sendung nie als ersetzt

    def _versand_merken(self, symbol: str, tx_hash: str, to: str, value: float, nonce: int,
                        roh: bytes = b"", betrag: int = 0) -> Dict:
        """roh: signierte Bytes, betrag: Rohbetrag. _unklar gilt, bis der Knoten bestaetigt."""
        tx = {
            "hash": tx_hash, "from": self._address, "to": to, "value": value, "nonce": nonce,
            "symbol": symbol, "timestamp": int(time.time()), "direction": "sent", "block": 0,
            "_roh": roh, "_betrag": betrag, "_unklar": True,
        }
        self._versendet.append(tx)
        return tx

    def _pruef_knoten(self):
        """Eigene Verbindung: kurz und ohne Wiederholung, sonst haelt ein stummer Knoten die Liste auf."""
        return Web3(Web3.HTTPProvider(self._rpc_url, request_kwargs={"timeout": 4},
                                      exception_retry_configuration=None))

    def _versand_pruefen(self, wartend: List[Dict], knoten=None):
        """Fragt den Ethereum-Knoten, ob eigene Sendungen schon in einem Block stehen."""
        try:
            knoten = knoten or self._pruef_knoten().eth
            for tx in wartend:
                try:
                    beleg = knoten.get_transaction_receipt(tx["hash"])
                except TransactionNotFound:
                    # Ersetzt: eine andere Sendung mit derselben Nummer steht im Block. "safe" ist
                    # einige Minuten alt, bis dahin kennen alle Server den Beleg der eigenen.
                    if (time.time() - tx["timestamp"] > self.VERWORFEN_NACH
                            and knoten.get_transaction_count(tx["from"], "safe") > tx["nonce"]):
                        tx.update(fehlschlag="Ersetzt, nichts übertragen", confirmed=True)
                    continue
                if beleg["status"] != 1:
                    logger.warning("Sendung fehlgeschlagen, nichts uebertragen: %s", tx["hash"])
                    tx.update(fehlschlag="Fehlgeschlagen, nichts übertragen", confirmed=True)
                tx["block"] = beleg["blockNumber"]
        except Exception as e:  # Knoten nicht erreichbar: beim naechsten Laden wieder
            logger.debug("Sendungen nicht pruefbar: %s", e)

    def mit_versendeten(self, symbol: str, txs: List[Dict], pruefen: bool = False) -> List[Dict]:
        """
        Ergaenzt eigene Sendungen, die in txs noch fehlen.

        pruefen=True fragt fuer wartende Sendungen den Knoten (nicht im Fenster-Thread).
        """
        bekannt = {t.get("hash"): t for t in txs}
        for tx in self._versendet:  # Stand des Anbieters uebernehmen
            fund = bekannt.get(tx["hash"]) or {}
            if fund.get("fehlschlag"):
                tx.update(fehlschlag=fund["fehlschlag"], confirmed=True)
            elif fund.get("block"):
                tx["block"] = fund["block"]
                tx.pop("fehlschlag", None)
        fehlend = [t for t in self._versendet if t["symbol"] == symbol and t["hash"] not in bekannt]
        wartend = [t for t in fehlend if not t["block"] and not t.get("fehlschlag")]
        if pruefen and wartend and self._rpc_url:
            self._versand_pruefen(wartend)
        return [_oeffentlich(t) for t in reversed(fehlend)] + txs

    def neue_fehlschlaege(self) -> List[Dict]:
        """Eigene gescheiterte Sendungen, die seit dem letzten Aufruf erkannt wurden (jede einmal)."""
        neu = [t for t in self._versendet if t.get("fehlschlag") and not t.get("_gemeldet")]
        for tx in neu:
            tx["_gemeldet"] = True
        return [_oeffentlich(t) for t in neu]

    def get_eth_history(self, address: str = None, limit: Optional[int] = 20) -> List[Dict]:
        """
        ETH-Transaktionen (Transfers und eigene Gebuehren), neueste zuerst.

        Ausgaenge enthalten die Gebuehr. Transaktionen ohne ETH-Betrag (z.B.
        wDOI-Transfers) erscheinen mit note="Netzwerkgebühr", gescheiterte
        zusaetzlich mit "fehlschlag". limit=None laedt alles.
        """
        addr = address or self._address
        if not addr:
            return []

        result = []
        for tx in self._account_history("txlist", addr, limit):
            # Fehlgeschlagene Transaktion: Betrag nicht uebertragen, Gebuehr faellig
            failed = str(tx.get("isError", "0")) == "1"
            value_wei = 0 if failed else int(tx.get("value") or 0)
            fee_wei = int(tx.get("gasUsed") or 0) * int(tx.get("gasPrice") or 0)
            from_us = (tx.get("from") or "").lower() == addr.lower()
            total_wei = value_wei + fee_wei if from_us else value_wei
            if total_wei <= 0:
                continue
            entry = {
                "hash": tx.get("hash", ""),
                "from": tx.get("from") or "",
                "to": tx.get("to") or "",
                "value": total_wei / 1e18,
                "symbol": "ETH",
                "timestamp": int(tx.get("timeStamp") or 0),
                "direction": "sent" if from_us else "received",
                "block": int(tx.get("blockNumber") or 0),
            }
            if from_us and value_wei == 0:
                entry["note"] = "Netzwerkgebühr"
            if failed:
                entry["fehlschlag"] = "Fehlgeschlagen, nichts übertragen"
            result.append(entry)
        return self.mit_versendeten("ETH", result, True) if addr == self._address else result

    def get_wdoi_history(self, address: str = None, limit: Optional[int] = 20) -> List[Dict]:
        """wDOI-Transfers (ERC-20), neueste zuerst. limit=None laedt alles."""
        addr = address or self._address
        contract = self.network.get("wdoi_contract")
        if not addr or not contract:
            return []

        decimals = self.network.get("wdoi_decimals", 18)
        result = [{
            "hash": tx.get("hash", ""),
            "from": tx.get("from") or "",
            "to": tx.get("to") or "",
            "value": int(tx.get("value") or 0) / 10 ** decimals,
            "symbol": "wDOI",
            "timestamp": int(tx.get("timeStamp") or 0),
            "direction": "received" if (tx.get("to") or "").lower() == addr.lower() else "sent",
            "block": int(tx.get("blockNumber") or 0),
            **({"log_index": tx["logIndex"]} if tx.get("logIndex") not in (None, "") else {}),
        } for tx in self._account_history("tokentx", addr, limit, contractaddress=contract)]
        return self.mit_versendeten("wDOI", result, True) if addr == self._address else result
