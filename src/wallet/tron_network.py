"""
Tron Netzwerk-Client (TronGrid API)

HTTP-basierter Client für die Tron-Blockchain:
- TRX-Saldo abfragen
- TRC-20 Token-Saldo abfragen (USDT)
- Transaktionen erstellen und senden
- Netzwerk-Status und Ressourcen abfragen

Verwendet die TronGrid HTTP API (keine zusätzlichen Dependencies nötig).
"""

import json
import logging
import threading
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

import requests
from urllib3.exceptions import NewConnectionError

from .fehler import VersandUnklar
from .tron_crypto import (
    tron_address_to_hex,
    hex_to_tron_address,
    validate_tron_address,
    sign_transaction,
    sha256,
)

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# Netzwerk-Parameter
# ──────────────────────────────────────────────

TRON_MAINNET = {
    "name": "tron-mainnet",
    "base_url": "https://api.trongrid.io",
    "chain_id": 1,
    
    # USDT TRC-20 Contract (Mainnet)
    "usdt_contract": "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t",
    "usdt_decimals": 6,
    
    # BIP-44
    "bip44_coin_type": 195,
    "bip44_path": "m/44'/195'/0'",
    
    # Einheiten
    "sun_per_trx": 1_000_000,  # 1 TRX = 1.000.000 SUN
    
    # Standard-Ressourcen
    "default_fee_limit": 100_000_000,  # 100 TRX max Fee für Smart Contracts
}

TRON_NILE_TESTNET = {
    "name": "tron-nile-testnet",
    "base_url": "https://nile.trongrid.io",
    "chain_id": 3,
    
    "usdt_contract": "TXLAQ63Xg1NAzckPwKHvzw7CSEmLMEqcdj",
    "usdt_decimals": 6,
    
    "bip44_coin_type": 195,
    "bip44_path": "m/44'/195'/0'",
    
    "sun_per_trx": 1_000_000,
    "default_fee_limit": 100_000_000,
}

# TronGrid setzt 60 Sekunden. Laenger darf eine Sendung nicht ausfuehrbar bleiben.
ABLAUF_MAX_MS = 10 * 60 * 1000

# Ablehnungen des Knotens, bei denen die Transaktion sicher nicht weitergereicht wurde
ABGELEHNT = {
    "SIGERROR", "CONTRACT_VALIDATE_ERROR", "CONTRACT_EXE_ERROR", "BANDWITH_ERROR", "TAPOS_ERROR",
    "TOO_BIG_TRANSACTION_ERROR", "TRANSACTION_EXPIRATION_ERROR", "SERVER_BUSY", "NO_CONNECTION",
    "BLOCK_UNSOLIDIFIED",
}


def nicht_uebertragen(e: Optional[BaseException]) -> bool:
    """
    True, wenn die Anfrage den Server sicher nicht erreicht hat oder abgewiesen wurde
    (keine Verbindung, HTTP 4xx). Gilt fuer Tron und Ethereum.
    """
    if isinstance(e, requests.exceptions.ConnectTimeout):
        return True
    if isinstance(e, requests.exceptions.HTTPError):
        status = e.response.status_code if e.response is not None else 0
        return 400 <= status < 500 and status != 408
    return (isinstance(e, requests.exceptions.ConnectionError) and bool(e.args)
            and isinstance(getattr(e.args[0], "reason", None), NewConnectionError))


# ──────────────────────────────────────────────
# Minimaler Protobuf-Reader (für Transaktions-Verifizierung)
# ──────────────────────────────────────────────

def _pb_read_varint(buf: bytes, pos: int) -> Tuple[int, int]:
    """Liest einen Protobuf-Varint. Gibt (Wert, neue Position) zurück."""
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ValueError("Protobuf-Varint überschreitet Pufferende")
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7
        if shift > 70:
            raise ValueError("Protobuf-Varint zu lang")


def _pb_parse_fields(buf: bytes) -> List[Tuple[int, int, Any]]:
    """
    Parst eine Protobuf-Nachricht in eine Liste von Feldern.

    Returns:
        Liste von (field_number, wire_type, value):
        - wire_type 0 (Varint): value = int
        - wire_type 1 (64-Bit) / 5 (32-Bit): value = bytes
        - wire_type 2 (Length-Delimited): value = bytes
    """
    fields = []
    pos = 0
    while pos < len(buf):
        tag, pos = _pb_read_varint(buf, pos)
        field_no = tag >> 3
        wire_type = tag & 0x07
        if wire_type == 0:  # Varint
            value, pos = _pb_read_varint(buf, pos)
        elif wire_type == 2:  # Length-Delimited
            length, pos = _pb_read_varint(buf, pos)
            if pos + length > len(buf):
                raise ValueError("Protobuf-Feld überschreitet Pufferende")
            value = buf[pos:pos + length]
            pos += length
        elif wire_type == 5:  # 32-Bit
            if pos + 4 > len(buf):
                raise ValueError("Protobuf-Feld überschreitet Pufferende")
            value = buf[pos:pos + 4]
            pos += 4
        elif wire_type == 1:  # 64-Bit
            if pos + 8 > len(buf):
                raise ValueError("Protobuf-Feld überschreitet Pufferende")
            value = buf[pos:pos + 8]
            pos += 8
        else:
            raise ValueError(f"Unbekannter Protobuf-Wire-Type: {wire_type}")
        fields.append((field_no, wire_type, value))
    return fields


def _pb_feld(field_no: int, value) -> bytes:
    """Kodiert ein Protobuf-Feld (int als Varint, bytes mit Laenge)."""
    def varint(n: int) -> bytes:
        out = bytearray()
        while n > 127:
            out.append(n & 127 | 128)
            n >>= 7
        return bytes(out + bytes([n]))

    if isinstance(value, int):
        return varint(field_no << 3) + varint(value)
    return varint(field_no << 3 | 2) + varint(len(value)) + value


# ──────────────────────────────────────────────
# TronGrid Client
# ──────────────────────────────────────────────

class TronClient:
    """
    HTTP-Client für die TronGrid API.
    
    Unterstützt:
    - TRX-Saldo und Account-Informationen
    - TRC-20 Token-Saldo (USDT)
    - TRX-Transfers
    - TRC-20 Token-Transfers (USDT)
    - Transaktions-History
    """
    
    def __init__(self, network: dict = None, api_key: str = ""):
        """
        Initialisiert den TronGrid Client.
        
        Args:
            network: Netzwerk-Parameter (default: TRON_MAINNET)
            api_key: Optionaler TronGrid API-Key für höhere Rate-Limits
        """
        self.network = network or TRON_MAINNET
        self.base_url = self.network["base_url"]
        self.api_key = api_key
        self._session = requests.Session()
        self._session.headers.update({
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        if api_key:
            self._session.headers["TRON-PRO-API-KEY"] = api_key
    
    # ──────────────────────────────────────────
    # Low-Level API
    # ──────────────────────────────────────────
    
    # Bei HTTP 429 (Rate-Limit, v.a. ohne API-Key) wird mit Backoff erneut
    # versucht. Das ist auch für broadcasttransaction sicher: Die signierte
    # Transaktion ist idempotent (gleiche txID), ein erneuter Broadcast
    # derselben TX kann nicht doppelt ausgeführt werden.
    _RETRY_DELAYS = (1.0, 2.0, 4.0)

    # Ohne API-Key sperrt TronGrid die Adresse nach drei Abfragen je Sekunde fuer
    # mehrere Sekunden. Kurz warten geht schneller. Gilt fuer alle Wallets zusammen.
    _ohne_key = deque(maxlen=3)
    _ohne_key_lock = threading.Lock()

    def _takt(self):
        if self.api_key:
            return
        with self._ohne_key_lock:
            if len(self._ohne_key) == 3:
                warten = self._ohne_key[0] + 1.1 - time.monotonic()
                if warten > 0:
                    time.sleep(warten)
            self._ohne_key.append(time.monotonic())

    def _request(self, method: str, endpoint: str, *, params: dict = None,
                 data: dict = None, timeout: int = 15) -> dict:
        """
        HTTP-Request an TronGrid API mit Retry bei Rate-Limit (429).

        Raises:
            ConnectionError: Bei Netzwerk- oder HTTP-Fehlern (damit Fehler
                             nicht fälschlich als Saldo 0 interpretiert werden)
        """
        url = f"{self.base_url}{endpoint}"
        last_error = None
        for attempt, delay in enumerate((0.0,) + self._RETRY_DELAYS):
            if delay:
                logger.warning(
                    f"TronGrid Rate-Limit (429) auf {endpoint} – "
                    f"warte {delay:.0f}s und versuche erneut "
                    f"({attempt}/{len(self._RETRY_DELAYS)})"
                )
                time.sleep(delay)
            self._takt()
            try:
                if method == "GET":
                    resp = self._session.get(url, params=params, timeout=timeout)
                else:
                    resp = self._session.post(url, json=data or {}, timeout=timeout)
                resp.raise_for_status()
                return resp.json()
            except requests.exceptions.HTTPError as e:
                last_error = e
                if e.response is not None and e.response.status_code == 429:
                    continue  # Rate-Limit → Backoff und erneut versuchen
                logger.error(f"TronGrid {method} {endpoint} fehlgeschlagen: {e}")
                raise ConnectionError(f"TronGrid nicht erreichbar: {e}") from e
            except requests.exceptions.RequestException as e:
                logger.error(f"TronGrid {method} {endpoint} fehlgeschlagen: {e}")
                raise ConnectionError(f"TronGrid nicht erreichbar: {e}") from e
        logger.error(f"TronGrid {method} {endpoint}: Rate-Limit trotz Retries")
        raise ConnectionError(
            "TronGrid Rate-Limit (429) – auch nach mehreren Versuchen. "
            "Tipp: Kostenlosen API-Key auf trongrid.io erstellen und in "
            "config.yaml unter tron.api_key eintragen."
        ) from last_error

    def _get(self, endpoint: str, params: dict = None, timeout: int = 15) -> dict:
        """GET-Request an TronGrid API (mit 429-Retry, siehe _request)."""
        return self._request("GET", endpoint, params=params, timeout=timeout)

    def _post(self, endpoint: str, data: dict = None, timeout: int = 15) -> dict:
        """POST-Request an TronGrid API (mit 429-Retry, siehe _request)."""
        return self._request("POST", endpoint, data=data, timeout=timeout)
    
    # ──────────────────────────────────────────
    # Netzwerk-Status
    # ──────────────────────────────────────────
    
    def get_block_height(self) -> Optional[int]:
        """Gibt die aktuelle Blockhöhe zurück (None bei Netzwerkfehler)."""
        try:
            data = self._post("/wallet/getnowblock")
        except ConnectionError:
            return None
        if data:
            return data.get("block_header", {}).get("raw_data", {}).get("number")
        return None

    def get_block_time(self) -> int:
        """Zeit des neuesten Blocks in Millisekunden (0, wenn nicht feststellbar)."""
        data = self._post("/wallet/getnowblock")
        return data.get("block_header", {}).get("raw_data", {}).get("timestamp", 0)

    def get_chain_parameters(self) -> Optional[List[dict]]:
        """Gibt die Tron-Chain-Parameter zurück (None bei Netzwerkfehler)."""
        try:
            data = self._get("/wallet/getchainparameters")
        except ConnectionError:
            return None
        if data:
            return data.get("chainParameter", [])
        return None
    
    def is_connected(self) -> bool:
        """Prüft die Verbindung zum Tron-Netzwerk."""
        return self.get_block_height() is not None
    
    # ──────────────────────────────────────────
    # Account & Saldo
    # ──────────────────────────────────────────
    
    def get_account(self, address: str) -> Optional[dict]:
        """
        Gibt Account-Informationen zurück.
        
        Args:
            address: Tron-Adresse (Base58Check oder Hex)

        Returns:
            Account-Daten oder None (wenn der Account nicht existiert)

        Raises:
            ConnectionError: Wenn TronGrid nicht erreichbar ist
        """
        data = self._post("/wallet/getaccount", {
            "address": address,
            "visible": True,
        })
        return data if data and "address" in data else None

    def get_trx_balance(self, address: str) -> int:
        """
        Gibt den TRX-Saldo in SUN zurück.

        Args:
            address: Tron-Adresse

        Returns:
            Saldo in SUN (1 TRX = 1.000.000 SUN), 0 wenn Account nicht existiert

        Raises:
            ConnectionError: Wenn TronGrid nicht erreichbar ist
                             (Netzwerkfehler werden NICHT als Saldo 0 maskiert)
        """
        account = self.get_account(address)
        if account is None:
            # Account existiert (noch) nicht auf der Chain → Saldo 0
            return 0
        return account.get("balance", 0)
    
    def get_account_resources(self, address: str) -> Optional[dict]:
        """
        Gibt Ressourcen-Informationen zurück (Bandbreite, Energie).
        
        Returns:
            Dict mit freeNetLimit, NetLimit, EnergyLimit, etc.
        """
        return self._post("/wallet/getaccountresource", {
            "address": address,
            "visible": True,
        })
    
    # ──────────────────────────────────────────
    # TRC-20 Token (USDT)
    # ──────────────────────────────────────────
    
    def get_trc20_balance(self, address: str, contract: str = None) -> int:
        """
        Gibt den TRC-20 Token-Saldo zurück (in Raw-Einheiten).
        
        Args:
            address: Tron-Adresse
            contract: Contract-Adresse (default: USDT)
        
        Returns:
            Token-Saldo in Raw-Einheiten (für USDT: 6 Dezimalstellen)

        Raises:
            ConnectionError: Wenn TronGrid nicht erreichbar ist
                             (Netzwerkfehler werden NICHT als Saldo 0 maskiert)
            ValueError: Bei ungültiger Adresse oder Contract-Adresse
        """
        if contract is None:
            contract = self.network["usdt_contract"]

        # TriggerConstantContract: balanceOf(address)
        owner_hex = tron_address_to_hex(address)
        contract_hex = tron_address_to_hex(contract)

        if not owner_hex or not contract_hex:
            raise ValueError(f"Ungültige Adresse oder Contract: {address} / {contract}")
        
        # ABI: balanceOf(address) = 0x70a08231 + padded address
        # Adresse: 20 Bytes → links mit Nullen auf 32 Bytes padden
        parameter = owner_hex[2:].rjust(64, "0")  # Ohne '41' Prefix, auf 64 Hex Zeichen
        
        data = self._post("/wallet/triggerconstantcontract", {
            "owner_address": address,
            "contract_address": contract,
            "function_selector": "balanceOf(address)",
            "parameter": parameter,
            "visible": True,
        })
        
        if not data or "constant_result" not in data:
            return 0
        
        results = data.get("constant_result", [])
        if not results or not results[0]:
            return 0
        
        try:
            return int(results[0], 16)
        except (ValueError, IndexError):
            return 0
    
    def get_usdt_balance(self, address: str) -> int:
        """Gibt den USDT-Saldo in Raw zurück (÷ 1.000.000 = USDT)."""
        return self.get_trc20_balance(address, self.network["usdt_contract"])
    
    # ──────────────────────────────────────────
    # Transaktions-History
    # ──────────────────────────────────────────
    
    # Sicherheitsgrenzen fuer die Pagination (TronGrid: max. 200 je Seite)
    PAGE_SIZE = 200
    MAX_TOTAL = 5000

    def _get_paged(self, endpoint: str, params: dict, limit: Optional[int]) -> List[dict]:
        """
        Holt eine TronGrid-Liste seitenweise (v0.9.8).

        TronGrid liefert je Antwort maximal 200 Eintraege und in
        meta.fingerprint einen Cursor fuer die naechste Seite. Vorher wurde
        nur die erste Seite (20 Eintraege) geladen, dadurch fehlten in der
        Transaktionsliste aeltere Buchungen.

        Args:
            endpoint: API-Pfad
            params: Basis-Parameter (ohne limit/fingerprint)
            limit: Maximale Gesamtzahl. None = alle (gedeckelt auf MAX_TOTAL).

        Returns:
            Liste der Eintraege (neueste zuerst, wie von TronGrid geliefert)
        """
        max_total = self.MAX_TOTAL if limit is None else max(1, min(limit, self.MAX_TOTAL))
        items: List[dict] = []
        fingerprint: Optional[str] = None
        max_pages = (max_total + self.PAGE_SIZE - 1) // self.PAGE_SIZE + 1

        for _ in range(max_pages):
            page_params = dict(params)
            page_params["limit"] = min(self.PAGE_SIZE, max_total - len(items))
            if fingerprint:
                page_params["fingerprint"] = fingerprint
            data = self._get(endpoint, page_params)
            page = data.get("data", []) if isinstance(data, dict) else []
            if not page:
                break
            items.extend(page)
            if len(items) >= max_total:
                break
            meta = data.get("meta", {}) if isinstance(data, dict) else {}
            fingerprint = meta.get("fingerprint") if isinstance(meta, dict) else None
            if not fingerprint:
                break

        return items[:max_total]

    def get_transactions(self, address: str, limit: Optional[int] = 20,
                         only_confirmed: bool = True) -> List[dict]:
        """
        Gibt die Transaktions-History einer Adresse zurück.

        Args:
            address: Tron-Adresse
            limit: Maximale Anzahl (default: 20). None = alle Seiten
                   (gedeckelt auf MAX_TOTAL).
            only_confirmed: Nur bestätigte Transaktionen

        Returns:
            Liste von Transaktions-Daten
        """
        params = {"only_confirmed": only_confirmed}
        return self._get_paged(f"/v1/accounts/{address}/transactions", params, limit)

    def get_trc20_transactions(self, address: str, contract: str = None,
                               limit: Optional[int] = 20) -> List[dict]:
        """
        Gibt TRC-20 Token-Transaktionen zurück.

        Args:
            address: Tron-Adresse
            contract: Contract-Adresse (default: USDT)
            limit: Maximale Anzahl. None = alle Seiten (gedeckelt auf MAX_TOTAL).

        Returns:
            Liste von TRC-20 Transaktions-Daten
        """
        if contract is None:
            contract = self.network["usdt_contract"]

        params = {"only_confirmed": True, "contract_address": contract}
        return self._get_paged(f"/v1/accounts/{address}/transactions/trc20", params, limit)

    # ──────────────────────────────────────────
    # TRX Transfer
    # ──────────────────────────────────────────
    
    def create_trx_transfer(self, from_address: str, to_address: str, amount_sun: int) -> Optional[dict]:
        """
        Erstellt eine unsignierte TRX-Transfer-Transaktion.
        
        Args:
            from_address: Absender-Adresse
            to_address: Empfänger-Adresse
            amount_sun: Betrag in SUN
        
        Returns:
            Unsignierte Transaktion oder None
        """
        if amount_sun <= 0:
            raise ValueError(f"Ungültiger Betrag: {amount_sun} SUN")
        
        if not validate_tron_address(to_address):
            raise ValueError(f"Ungültige Empfänger-Adresse: {to_address}")
        
        data = self._post("/wallet/createtransaction", {
            "owner_address": from_address,
            "to_address": to_address,
            "amount": amount_sun,
            "visible": True,
        })
        
        if data and "txID" in data:
            return data
        
        logger.error(f"TRX Transfer fehlgeschlagen: {data}")
        return None
    
    # ──────────────────────────────────────────
    # TRC-20 Transfer (USDT)
    # ──────────────────────────────────────────
    
    @staticmethod
    def _transfer_parameter(to_address: str, amount_raw: int) -> str:
        """ABI-Parameter von transfer(address,uint256): beide auf 32 Bytes aufgefuellt."""
        to_hex = tron_address_to_hex(to_address)
        if not to_hex:
            raise ValueError(f"Kann Adresse nicht konvertieren: {to_address}")
        return to_hex[2:].rjust(64, "0") + format(amount_raw, "064x")

    def estimate_trc20_energy(self, from_address: str, to_address: str, amount_raw: int) -> int:
        """
        Energie eines USDT-Transfers laut Probelauf ohne Sendung (0: nicht feststellbar).

        Raises:
            ValueError: Der Vertrag lehnt die Sendung ab
        """
        data = self._post("/wallet/triggerconstantcontract", {
            "owner_address": from_address,
            "contract_address": self.network["usdt_contract"],
            "function_selector": "transfer(address,uint256)",
            "parameter": self._transfer_parameter(to_address, amount_raw),
            "visible": True,
        })
        if (data.get("transaction", {}).get("ret") or [{}])[0].get("ret") == "FAILED":
            raise ValueError("Die Sendung würde scheitern, der USDT-Vertrag lehnt sie ab.")
        return data.get("energy_used", 0)

    def create_trc20_transfer(
        self,
        from_address: str,
        to_address: str,
        amount_raw: int,
        contract: str = None,
        fee_limit: int = None,
    ) -> Optional[dict]:
        """
        Erstellt eine unsignierte TRC-20 Transfer-Transaktion.
        
        Args:
            from_address: Absender-Adresse
            to_address: Empfänger-Adresse
            amount_raw: Betrag in Raw-Einheiten (für USDT: × 1.000.000)
            contract: Contract-Adresse (default: USDT)
            fee_limit: Maximale Fee in SUN (default: Netzwerk-Standard)
        
        Returns:
            Unsignierte Transaktion oder None
        """
        if contract is None:
            contract = self.network["usdt_contract"]
        if fee_limit is None:
            fee_limit = self.network["default_fee_limit"]
        
        if amount_raw <= 0:
            raise ValueError(f"Ungültiger Betrag: {amount_raw}")
        
        if not validate_tron_address(to_address):
            raise ValueError(f"Ungültige Empfänger-Adresse: {to_address}")
        
        data = self._post("/wallet/triggersmartcontract", {
            "owner_address": from_address,
            "contract_address": contract,
            "function_selector": "transfer(address,uint256)",
            "parameter": self._transfer_parameter(to_address, amount_raw),
            "fee_limit": fee_limit,
            "call_value": 0,
            "visible": True,
        })
        
        if data and "transaction" in data:
            result = data.get("result", {})
            if result.get("result", False):
                return data["transaction"]
            else:
                msg = bytes.fromhex(result.get("message", "")).decode("utf-8", errors="ignore") if result.get("message") else "Unbekannter Fehler"
                logger.error(f"TRC-20 Transfer fehlgeschlagen: {msg}")
                return None
        
        logger.error(f"TRC-20 Transfer fehlgeschlagen: {data}")
        return None
    
    # ──────────────────────────────────────────
    # Signierung & Broadcast
    # ──────────────────────────────────────────
    
    def sign_and_broadcast(
        self,
        unsigned_tx: dict,
        private_key: bytes,
        expected: Optional[dict] = None,
    ) -> dict:
        """Signiert eine Transaktion lokal und sendet sie ans Netzwerk (siehe sign_checked, broadcast)."""
        signed_tx, _ = self.sign_checked(unsigned_tx, private_key, expected)
        return self.broadcast(signed_tx)

    def sign_checked(
        self,
        unsigned_tx: dict,
        private_key: bytes,
        expected: Optional[dict] = None,
    ) -> Tuple[dict, int]:
        """
        Prueft und signiert eine Transaktion lokal, sendet nichts.

        SICHERHEIT: Es wird NIEMALS blind die vom Server gelieferte txID
        signiert. Stattdessen wird der Hash lokal aus raw_data_hex berechnet
        und gegen die txID geprüft. Optional wird zusätzlich der Inhalt der
        Transaktion (Empfänger, Betrag, Contract) gegen die ursprüngliche
        Anforderung verifiziert.

        Args:
            unsigned_tx: Unsignierte Transaktion (von create_*_transfer)
            private_key: 32-Byte Private Key
            expected: Optionale erwartete Transaktionsdaten zur Verifizierung:
                TRX-Transfer:
                    {"type": "TransferContract",
                     "owner_address": "41..." (Hex),
                     "to_address": "41..." (Hex),
                     "amount": <int, SUN>}
                TRC-20-Transfer:
                    {"type": "TriggerSmartContract",
                     "owner_address": "41..." (Hex),
                     "contract_address": "41..." (Hex),
                     "to_address": "41..." (Hex),
                     "amount": <int, Raw-Einheiten>,
                     "fee_limit": <int, SUN, default: 100 TRX>}

        Returns:
            (signierte Transaktion, Ablaufzeit in Millisekunden)

        Raises:
            RuntimeError: Wenn raw_data_hex fehlt, die txID nicht zum lokal
                          berechneten Hash passt oder die Transaktionsdaten
                          von der Anforderung abweichen
        """
        # txID ist der Hash der raw_data
        tx_id = unsigned_tx.get("txID")
        if not tx_id:
            raise RuntimeError("Transaktion hat keine txID")

        # SICHERHEIT 1: txID lokal aus raw_data_hex nachrechnen –
        # niemals blind den vom Server gelieferten Hash signieren!
        raw_data_hex = unsigned_tx.get("raw_data_hex")
        if not raw_data_hex:
            raise RuntimeError(
                "Transaktion hat kein raw_data_hex – Signierung verweigert "
                "(blindes Signieren der Server-txID wäre unsicher)"
            )

        try:
            raw_data = bytes.fromhex(raw_data_hex)
        except ValueError as e:
            raise RuntimeError(f"Ungültiges raw_data_hex: {e}") from e

        tx_hash = sha256(raw_data)
        if tx_hash.hex() != tx_id.lower():
            raise RuntimeError(
                "txID stimmt nicht mit SHA-256(raw_data_hex) überein — "
                "möglicher Angriff, Signierung abgebrochen"
            )

        # SICHERHEIT 2: Inhalt der Transaktion gegen die ursprüngliche
        # Anforderung verifizieren (Empfänger, Betrag, Contract)
        ablauf = self._verify_raw_data(raw_data, expected) if expected is not None else 0

        # Signieren (lokal berechneter Hash, nicht die Server-txID)
        signature = sign_transaction(tx_hash, private_key)

        # Signatur zur Transaktion hinzufügen
        signed_tx = unsigned_tx.copy()
        signed_tx["signature"] = [signature.hex()]

        return signed_tx, ablauf

    def broadcast(self, signed_tx: dict, symbol: str = "", neu: bool = True) -> dict:
        """
        Sendet eine signierte Transaktion, ohne Antwort ein zweites Mal. Dieselbe
        Transaktion (gleiche txID) kann nur einmal ausgefuehrt werden.

        Args:
            neu: Erste Uebertragung. Nur dann heisst eine Ablehnung sicher, dass
                 nichts unterwegs ist.

        Returns:
            {"txID": ..., "result": ...}

        Raises:
            RuntimeError: Vom Knoten abgelehnt, nichts uebertragen
            ConnectionError: TronGrid nicht erreichbar, nichts uebertragen
            VersandUnklar: Uebertragen, aber ohne Bestaetigung
        """
        tx_id = signed_tx["txID"]
        for versuch in (1, 2):
            try:
                result = self._post("/wallet/broadcasttransaction", signed_tx)
            except ConnectionError as e:
                if neu and versuch == 1 and nicht_uebertragen(e.__cause__):
                    raise
                msg = str(e)
                continue
            result = result if isinstance(result, dict) else {}
            code = result.get("code")
            if result.get("result") or code == "DUP_TRANSACTION_ERROR":  # schon im Netz
                logger.info(f"Transaktion gesendet: {tx_id}")
                return {"txID": tx_id, "result": result}

            msg = result.get("message") or code or "Keine Antwort"
            try:
                # TronGrid liefert Fehlermeldungen oft Hex-kodiert
                msg = bytes.fromhex(msg).decode("utf-8", errors="ignore")
            except (ValueError, TypeError):
                pass
            if neu and versuch == 1 and code in ABGELEHNT:
                logger.error(f"Broadcast fehlgeschlagen: {msg}")
                raise RuntimeError(f"Broadcast fehlgeschlagen: {msg}")
        logger.warning(f"Sendung ohne Bestaetigung: {tx_id} ({msg})")
        raise VersandUnklar(tx_id, symbol, str(msg))

    @staticmethod
    def _verify_raw_data(raw_data: bytes, expected: dict) -> int:
        """
        Baut die erwartete Transaktion (Tron-Protobuf) aus den eigenen Werten
        nach und vergleicht sie bytegenau. Wirft RuntimeError bei jeder Abweichung,
        gibt sonst die Ablaufzeit in Millisekunden zurueck.

        Nur Felder zu lesen genuegt nicht: Steht ein Feld doppelt da, gilt fuer
        den Tron-Knoten das letzte. Der Vergleich schliesst auch unbekannte Felder,
        Memo, Permission_id, call_value und Token-Werte aus.

        Schema (Tron Transaction.raw):
            1 = ref_block_bytes, 4 = ref_block_hash, 8 = expiration,
            11 = Contract (1 = type, 2 = parameter), 14 = timestamp, 18 = fee_limit
            parameter (Any): 1 = type_url, 2 = value
        """
        mismatch = RuntimeError(
            "Transaktionsdaten vom Server weichen von der Anforderung ab "
            "— möglicher Angriff"
        )
        typ = expected.get("type", "")
        if typ not in ("TransferContract", "TriggerSmartContract"):
            raise mismatch
        owner, to = (bytes.fromhex(expected[k]) for k in ("owner_address", "to_address"))
        amount = int(expected["amount"])
        if typ == "TransferContract":
            nummer, fee_limit = 1, 0
            value = _pb_feld(1, owner) + _pb_feld(2, to) + _pb_feld(3, amount)
        else:
            nummer, fee_limit = 31, int(expected.get("fee_limit", TRON_MAINNET["default_fee_limit"]))
            # transfer(address,uint256) = Selector a9059cbb + Empfaenger + Betrag je 32 Bytes
            call_data = bytes.fromhex("a9059cbb") + to[1:].rjust(32, b"\x00") + amount.to_bytes(32, "big")
            value = (_pb_feld(1, owner) + _pb_feld(2, bytes.fromhex(expected["contract_address"]))
                     + _pb_feld(4, call_data))
        contract = _pb_feld(1, nummer) + _pb_feld(
            2, _pb_feld(1, b"type.googleapis.com/protocol." + typ.encode()) + _pb_feld(2, value))

        # Diese vier Werte bestimmt der Server
        try:
            felder = {no: wert for no, _, wert in _pb_parse_fields(raw_data)}
        except ValueError as e:
            raise RuntimeError(f"Transaktion nicht dekodierbar: {e}") from e
        block, block_hash, ablauf, zeit = (felder.get(no) for no in (1, 4, 8, 14))
        if not (isinstance(block, bytes) and len(block) == 2
                and isinstance(block_hash, bytes) and len(block_hash) == 8
                and isinstance(ablauf, int) and isinstance(zeit, int)):
            raise mismatch
        erwartet = (_pb_feld(1, block) + _pb_feld(4, block_hash) + _pb_feld(8, ablauf)
                    + _pb_feld(11, contract) + _pb_feld(14, zeit)
                    + (_pb_feld(18, fee_limit) if fee_limit else b""))
        if raw_data != erwartet:
            raise mismatch
        if ablauf > time.time() * 1000 + ABLAUF_MAX_MS:
            raise RuntimeError(
                "Die Ablaufzeit der Tron-Transaktion liegt zu weit in der Zukunft, nichts gesendet. "
                "Bitte prüfen, ob die Uhr des Rechners richtig geht.")
        return ablauf

    # ──────────────────────────────────────────
    # Transaktions-Status
    # ──────────────────────────────────────────
    
    def get_transaction_info(self, tx_id: str) -> Optional[dict]:
        """
        Gibt detaillierte Informationen zu einer Transaktion zurück.
        
        Args:
            tx_id: Transaktions-ID (Hash)
        
        Returns:
            Transaktions-Info (Fee, Blocknum, Receipt, etc.)
        """
        return self._post("/wallet/gettransactioninfobyid", {"value": tx_id})
    
    def get_transaction(self, tx_id: str) -> Optional[dict]:
        """Gibt eine Transaktion anhand der ID zurück."""
        return self._post("/wallet/gettransactionbyid", {"value": tx_id, "visible": True})
    
    # ──────────────────────────────────────────
    # Cleanup
    # ──────────────────────────────────────────
    
    def close(self):
        """Schließt die HTTP-Session."""
        self._session.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, *args):
        self.close()
