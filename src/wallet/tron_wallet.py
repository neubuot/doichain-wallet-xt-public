"""
Tron Wallet – TRX + USDT (TRC-20)

Vollständiges HD-Wallet für das Tron-Netzwerk:
- BIP-39 Seed → BIP-44 Schlüsselableitung (m/44'/195'/0'/0/x)
- TRX-Saldo und Transfers
- USDT TRC-20 Saldo und Transfers
- Transaktions-History
- Lokale Signierung (Private Keys verlassen nie das Gerät)

Verwendet die gleiche BIP-39 Seed-Phrase wie das DOI-Wallet
(verschiedene BIP-44 Ableitungspfade).
"""

import logging
import threading
import time
from typing import Dict, List, Optional, Tuple

from mnemonic import Mnemonic

from .bip39_wordlist import get_mnemonic
from .fehler import VersandUnklar

from .tron_crypto import (
    derive_tron_address_from_seed,
    validate_tron_address,
    sun_to_trx,
    trx_to_sun,
    raw_to_usdt,
    usdt_to_raw,
    tron_address_to_hex,
)
from .tron_network import (
    TronClient,
    TRON_MAINNET,
    TRON_NILE_TESTNET,
)

logger = logging.getLogger(__name__)

SUN_JE_BYTE = 1_000            # Bandbreite ohne freies Kontingent
SUN_NEUES_KONTO = 1_100_000    # Erste TRX-Sendung an eine noch nicht aktive Adresse
USDT_RESERVE_TRX = 30.0        # Mindestens noetig, auch Annahme ohne Schaetzung
GEBUEHR_HOCH_TRX = 40.0        # Ab hier ausdruecklich nachfragen
# Nach der Ablaufzeit noch so lange warten: Ein zweiter Server kann zurueckliegen
ABLAUF_RESERVE_MS = 60_000
# So lange gilt die Schaetzung aus versand_vorbereiten() beim Senden weiter (Sekunden).
# Ohne API-Key drosselt TronGrid schon nach wenigen Abfragen.
PLAN_GUELTIG = 180

# Vom Pruefen bis zum Uebertragen darf nur eine Sendung laufen
_SENDESPERRE = threading.Lock()
# Eigene Sendungen je Adresse, sie ueberdauern Sperren und erneutes Oeffnen des Wallets
_SENDUNGEN: Dict[str, List[dict]] = {}

_GESPERRT = {
    "41" + "0" * 40: "Das ist die Nulladresse. Dorthin Gesendetes ist für immer verloren.",
    **{tron_address_to_hex(netz["usdt_contract"]):
       "Das ist die Adresse des USDT-Vertrags, kein Empfänger. Dorthin Gesendetes ist für immer verloren."
       for netz in (TRON_MAINNET, TRON_NILE_TESTNET)},
}


def empfaenger_gesperrt(address: str) -> Optional[str]:
    """Grund, warum an diese Adresse nie gesendet wird, sonst None (ohne Netz)."""
    address = str(address or "").strip()
    return _GESPERRT.get(tron_address_to_hex(address) or address.lower())


class TronWallet:
    """
    HD-Wallet für Tron (TRX + USDT TRC-20).
    
    Verwendung:
        # Neues Wallet erstellen
        wallet = TronWallet()
        mnemonic = wallet.create()
        
        # Bestehendes Wallet wiederherstellen
        wallet = TronWallet()
        wallet.restore("abandon ability able ... zone zoo")
        
        # Saldo abfragen
        balance = wallet.get_trx_balance()
        usdt = wallet.get_usdt_balance()
        
        # TRX senden
        result = wallet.send_trx("TDestAddr...", 10.0)
        
        # USDT senden
        result = wallet.send_usdt("TDestAddr...", 100.0)
    """
    
    def __init__(self, network: dict = None, api_key: str = ""):
        """
        Initialisiert das Tron-Wallet.
        
        Args:
            network: Netzwerk-Parameter (default: TRON_MAINNET)
            api_key: TronGrid API-Key (optional, für höhere Rate-Limits)
        """
        self.network = network or TRON_MAINNET
        self.client = TronClient(self.network, api_key)
        
        # Wallet-State
        self._seed: Optional[bytes] = None
        self._mnemonic: Optional[str] = None
        self._addresses: Dict[int, dict] = {}  # index → {address, privkey, pubkey}
        self._address_count = 5  # Standard: 5 Adressen vorableiten
        self._versendet: List[dict] = []  # eigene Sendungen dieser Sitzung
        self._plan: Tuple = (None, 0, 0)  # letzte Schätzung: Sendung, Zeit, SUN
    
    # ──────────────────────────────────────────
    # Wallet erstellen / wiederherstellen
    # ──────────────────────────────────────────
    
    def create(self, strength: int = 256, passphrase: str = "") -> str:
        """
        Erstellt ein neues Wallet mit zufälliger Seed-Phrase.
        
        Args:
            strength: Seed-Stärke in Bits (256 = 24 Wörter, 128 = 12 Wörter)
            passphrase: Optionale BIP-39 Passphrase
        
        Returns:
            Mnemonic Seed-Phrase (SICHER AUFBEWAHREN!)
        """
        mnemo = get_mnemonic()
        self._mnemonic = mnemo.generate(strength)
        self._seed = mnemo.to_seed(self._mnemonic, passphrase)
        
        # Adressen vorableiten
        self._derive_addresses()
        
        logger.info(f"Neues Tron-Wallet erstellt: {self.primary_address}")
        return self._mnemonic
    
    def restore(self, mnemonic: str, passphrase: str = "") -> str:
        """
        Stellt ein Wallet aus einer Seed-Phrase wieder her.
        
        Args:
            mnemonic: BIP-39 Seed-Phrase (12 oder 24 Wörter)
            passphrase: Optionale BIP-39 Passphrase
        
        Returns:
            Primäre Tron-Adresse
        """
        mnemo = get_mnemonic()
        if not mnemo.check(mnemonic):
            raise ValueError("Ungültige Seed-Phrase!")
        
        self._mnemonic = mnemonic.strip()
        self._seed = mnemo.to_seed(self._mnemonic, passphrase)
        
        # Adressen vorableiten
        self._derive_addresses()
        
        logger.info(f"Tron-Wallet wiederhergestellt: {self.primary_address}")
        return self.primary_address
    
    def restore_from_seed(self, seed: bytes) -> str:
        """
        Stellt ein Wallet direkt aus einem BIP-39 Seed wieder her.
        
        Args:
            seed: 64-Byte BIP-39 Seed
        
        Returns:
            Primäre Tron-Adresse
        """
        if len(seed) != 64:
            raise ValueError(f"Ungültige Seed-Länge: {len(seed)} (erwartet: 64)")
        
        self._seed = seed
        self._mnemonic = None
        
        self._derive_addresses()
        
        logger.info(f"Tron-Wallet aus Seed wiederhergestellt: {self.primary_address}")
        return self.primary_address
    
    def _derive_addresses(self, count: int = None):
        """Leitet Adressen aus dem Seed ab."""
        if self._seed is None:
            raise RuntimeError("Wallet nicht initialisiert")
        
        count = count or self._address_count
        for i in range(count):
            if i not in self._addresses:
                address, privkey, pubkey = derive_tron_address_from_seed(
                    self._seed, account=0, index=i
                )
                self._addresses[i] = {
                    "address": address,
                    "privkey": privkey,
                    "pubkey": pubkey,
                    "index": i,
                    "path": f"m/44'/195'/0'/0/{i}",
                }
        self._versendet = _SENDUNGEN.setdefault(self.primary_address, [])
    
    # ──────────────────────────────────────────
    # Adressen
    # ──────────────────────────────────────────
    
    @property
    def primary_address(self) -> Optional[str]:
        """Gibt die primäre Tron-Adresse zurück (Index 0)."""
        if 0 in self._addresses:
            return self._addresses[0]["address"]
        return None
    
    @property
    def is_initialized(self) -> bool:
        """Prüft ob das Wallet initialisiert ist."""
        return self._seed is not None
    
    def get_address(self, index: int = 0) -> str:
        """
        Gibt eine Tron-Adresse für den gegebenen Index zurück.
        
        Args:
            index: Adress-Index (default: 0)
        
        Returns:
            Tron-Adresse
        """
        if index not in self._addresses:
            self._derive_addresses(index + 1)
        return self._addresses[index]["address"]
    
    def get_all_addresses(self) -> List[str]:
        """Gibt alle abgeleiteten Adressen zurück."""
        return [info["address"] for info in sorted(self._addresses.values(), key=lambda x: x["index"])]
    
    def _get_privkey(self, address: str) -> Optional[bytes]:
        """Gibt den Private Key für eine Adresse zurück."""
        for info in self._addresses.values():
            if info["address"] == address:
                return info["privkey"]
        return None

    @staticmethod
    def _to_hex_address(address: str) -> str:
        """Konvertiert eine Tron-Adresse (Base58Check oder Hex) in Hex (41...)."""
        if address.startswith("41") and len(address) == 42:
            return address.lower()
        hex_addr = tron_address_to_hex(address)
        if not hex_addr:
            raise ValueError(f"Kann Adresse nicht konvertieren: {address}")
        return hex_addr
    
    # ──────────────────────────────────────────
    # Saldo-Abfragen
    # ──────────────────────────────────────────
    
    def get_trx_balance(self, address: str = None) -> float:
        """
        Gibt den TRX-Saldo in TRX zurück.
        
        Args:
            address: Tron-Adresse (default: primäre Adresse)
        
        Returns:
            Saldo in TRX
        """
        addr = address or self.primary_address
        if not addr:
            raise RuntimeError("Wallet nicht initialisiert")
        
        sun = self.client.get_trx_balance(addr)
        return sun_to_trx(sun)
    
    def get_trx_balance_sun(self, address: str = None) -> int:
        """Gibt den TRX-Saldo in SUN zurück."""
        addr = address or self.primary_address
        if not addr:
            raise RuntimeError("Wallet nicht initialisiert")
        return self.client.get_trx_balance(addr)
    
    def get_usdt_balance(self, address: str = None) -> float:
        """
        Gibt den USDT-Saldo zurück.
        
        Args:
            address: Tron-Adresse (default: primäre Adresse)
        
        Returns:
            Saldo in USDT
        """
        addr = address or self.primary_address
        if not addr:
            raise RuntimeError("Wallet nicht initialisiert")
        
        raw = self.client.get_usdt_balance(addr)
        return raw_to_usdt(raw)
    
    def get_total_balance(self, address: str = None) -> dict:
        """
        Gibt alle Salden einer Adresse zurück.
        
        Returns:
            Dict mit {trx, trx_sun, usdt, usdt_raw, address}
        """
        addr = address or self.primary_address
        if not addr:
            raise RuntimeError("Wallet nicht initialisiert")
        
        trx_sun = self.client.get_trx_balance(addr)
        usdt_raw = self.client.get_usdt_balance(addr)
        
        return {
            "address": addr,
            "trx": sun_to_trx(trx_sun),
            "trx_sun": trx_sun,
            "usdt": raw_to_usdt(usdt_raw),
            "usdt_raw": usdt_raw,
        }
    
    def get_all_balances(self) -> List[dict]:
        """Gibt die Salden aller Adressen zurück."""
        results = []
        for info in sorted(self._addresses.values(), key=lambda x: x["index"]):
            balance = self.get_total_balance(info["address"])
            balance["index"] = info["index"]
            balance["path"] = info["path"]
            results.append(balance)
        return results
    
    def get_resources(self, address: str = None) -> Optional[dict]:
        """
        Gibt Ressourcen-Informationen zurück (Bandbreite, Energie).
        
        Returns:
            Dict mit Bandbreite und Energie-Informationen
        """
        addr = address or self.primary_address
        if not addr:
            raise RuntimeError("Wallet nicht initialisiert")
        
        resources = self.client.get_account_resources(addr)
        if not resources:
            return None
        
        return {
            "bandwidth_free": resources.get("freeNetLimit", 0),
            "bandwidth_used": resources.get("freeNetUsed", 0),
            "bandwidth_staked": resources.get("NetLimit", 0),
            "energy_limit": resources.get("EnergyLimit", 0),
            "energy_used": resources.get("EnergyUsed", 0),
        }
    
    # ──────────────────────────────────────────
    # Senden (TRX und USDT)
    # ──────────────────────────────────────────
    
    def versand_vorbereiten(self, symbol: str, to_address: str, amount: float) -> dict:
        """
        Prüft eine Sendung und rechnet die Gebühr aus, signiert und sendet nichts.
        
        Returns:
            {"gebuehr": float, "waehrung": "TRX", "geschaetzt": True, "hoch": bool, "hinweise": [str]}
        
        Raises:
            ValueError: Empfänger gesperrt, zu wenig Guthaben oder Gebühr über dem Limit
            VersandUnklar: Dieselbe Sendung ist noch ungeklärt
            ConnectionError: Wenn TronGrid nicht erreichbar ist
        """
        symbol = symbol.upper()
        von, betrag = self._eingabe(symbol, to_address, amount)
        with _SENDESPERRE:
            offen = self._ungeklaert(symbol, von, to_address, betrag)
            if offen:
                if not offen["im_netz"]:
                    raise VersandUnklar(offen["signed"]["txID"], symbol, "noch ungeklärt")
                offen["unklar"] = False
            guthaben = self._guthaben_pruefen(symbol, von, betrag)
            gebuehr, hinweise = self._gebuehr(symbol, von, to_address, betrag)
            self._plan = ((symbol, von, to_address, betrag), time.monotonic(), gebuehr)
            hinweise += [
                f"Dieselbe Sendung wurde bereits übertragen ({tx['signed']['txID']}). "
                "Das wäre eine zweite Zahlung."
                for tx in self._gleiche(symbol, von, to_address, betrag) if self._noch_gueltig(tx)]
        if guthaben < gebuehr + (betrag if symbol == "TRX" else 0):
            raise ValueError(
                f"Unzureichender TRX-Saldo: {sun_to_trx(guthaben):.6f} TRX, "
                f"die Netzwerkgebühr beträgt rund {sun_to_trx(gebuehr):.6f} TRX."
            )
        if gebuehr > self.network["default_fee_limit"]:
            raise ValueError(f"Die Netzwerkgebühr wäre mit rund {sun_to_trx(gebuehr):.2f} TRX "
                             "ungewöhnlich hoch, bitte später noch einmal versuchen.")
        return {"gebuehr": sun_to_trx(gebuehr), "waehrung": "TRX", "geschaetzt": True,
                "hoch": sun_to_trx(gebuehr) >= GEBUEHR_HOCH_TRX, "hinweise": hinweise}
    
    def send_trx(
        self,
        to_address: str,
        amount_trx: float,
        from_address: str = None,
        max_gebuehr: float = None,
    ) -> dict:
        """
        Sendet TRX an eine Adresse.
        
        Args:
            to_address: Empfänger-Adresse
            amount_trx: Betrag in TRX
            from_address: Absender-Adresse (default: primäre Adresse)
            max_gebuehr: Höchste zugestimmte Gebühr in TRX (default: ungeprüft)
        
        Returns:
            Ergebnis mit txID
        
        Raises:
            ValueError: Bei ungültiger Adresse, unzureichendem Saldo oder
                        gestiegener Gebühr
            RuntimeError: Wenn Wallet nicht initialisiert, die Transaktion
                          nicht verifiziert werden kann oder der Knoten sie
                          ablehnt
            ConnectionError: Wenn TronGrid nicht erreichbar ist
            VersandUnklar: Übertragen, aber ohne Bestätigung
        """
        return self._senden("TRX", to_address, amount_trx, from_address, max_gebuehr)
    
    def send_usdt(
        self,
        to_address: str,
        amount_usdt: float,
        from_address: str = None,
        fee_limit_trx: float = 100.0,
        max_gebuehr: float = None,
    ) -> dict:
        """
        Sendet USDT (TRC-20) an eine Adresse.
        
        WICHTIG: Für TRC-20 Transfers werden TRX als Gas benötigt!
        Ohne gestakte Energie typisch ~13–30 TRX pro USDT-Transfer.
        
        Args:
            to_address: Empfänger-Adresse
            amount_usdt: Betrag in USDT
            from_address: Absender-Adresse (default: primäre Adresse)
            fee_limit_trx: Maximale Fee in TRX (default: 100)
            max_gebuehr: Höchste zugestimmte Gebühr in TRX, verglichen mit der Schätzung

        Returns und Raises: wie send_trx()
        """
        return self._senden("USDT", to_address, amount_usdt, from_address, max_gebuehr,
                            trx_to_sun(fee_limit_trx))
    
    def erneut_uebertragen(self, tx_id: str) -> str:
        """
        Überträgt eine ungeklärte Sendung unverändert noch einmal. Dieselbe
        signierte Transaktion kann nur einmal ausgeführt werden.
        """
        with _SENDESPERRE:
            tx = next((t for t in self._versendet if t["signed"]["txID"] == tx_id), None)
            if tx is None or not self._noch_gueltig(tx):
                raise ValueError("Diese Sendung ist abgelaufen oder gescheitert, es wurde nichts übertragen")
            return self._erneut(tx)["txID"]
    
    def _senden(self, symbol: str, to_address: str, amount: float, from_address: Optional[str],
                max_gebuehr: Optional[float], fee_limit: int = 0) -> dict:
        von, betrag = self._eingabe(symbol, to_address, amount, from_address)
        privkey = self._get_privkey(von)
        if not privkey:
            raise ValueError(f"Kein Private Key für Adresse: {von}")
        
        with _SENDESPERRE:
            offen = self._ungeklaert(symbol, von, to_address, betrag)
            if offen:
                return self._erneut(offen)
            self._guthaben_pruefen(symbol, von, betrag)
            if max_gebuehr is not None:
                plan, zeit, gebuehr = self._plan
                if plan != (symbol, von, to_address, betrag) or time.monotonic() - zeit > PLAN_GUELTIG:
                    gebuehr, _ = self._gebuehr(symbol, von, to_address, betrag)
                gebuehr = sun_to_trx(gebuehr)
                if gebuehr > float(max_gebuehr):
                    raise ValueError(f"Die Gebühr ist gestiegen, auf rund {gebuehr:.6f} TRX. "
                                     "Nichts gesendet, bitte neu bestätigen.")
                # Die Schätzung prüft nur das Wallet, das fee_limit setzt das Netz durch
                fee_limit = min(fee_limit, trx_to_sun(max_gebuehr))
            
            expected = {
                "owner_address": self._to_hex_address(von),
                "to_address": self._to_hex_address(to_address),
                "amount": betrag,
            }
            if symbol == "TRX":
                unsigned_tx = self.client.create_trx_transfer(von, to_address, betrag)
                expected["type"] = "TransferContract"
            else:
                unsigned_tx = self.client.create_trc20_transfer(von, to_address, betrag, fee_limit=fee_limit)
                expected.update(type="TriggerSmartContract", fee_limit=fee_limit,
                                contract_address=self._to_hex_address(self.network["usdt_contract"]))
            if not unsigned_tx:
                raise RuntimeError(f"Konnte {symbol}-Transaktion nicht erstellen")
            
            # Nur signieren, was exakt der Anforderung entspricht
            signed_tx, ablauf = self.client.sign_checked(unsigned_tx, privkey, expected)
            # Vor dem Übertragen merken: Die Antwort kann verloren gehen
            tx = {"symbol": symbol, "from": von, "to": to_address, "betrag": betrag,
                  "signed": signed_tx, "ablauf": ablauf, "unklar": True, "im_netz": False}
            self._versendet.append(tx)
            try:
                result = self.client.broadcast(signed_tx, symbol)
            except VersandUnklar:
                raise
            except (ConnectionError, RuntimeError):  # sicher nichts übertragen
                self._versendet.remove(tx)
                raise
            tx["unklar"] = False
        
        logger.info(f"{symbol} gesendet: {amount} {symbol} → {to_address}")
        return result
    
    def _eingabe(self, symbol: str, to_address: str, amount: float,
                 from_address: str = None) -> Tuple[str, int]:
        """Prüft Empfänger und Betrag ohne Netz, gibt Absender und Rohbetrag zurück."""
        if symbol not in ("TRX", "USDT"):
            raise ValueError(f"Unbekannte Währung: {symbol}")
        von = from_address or self.primary_address
        if not von:
            raise RuntimeError("Wallet nicht initialisiert")
        if not validate_tron_address(to_address):
            raise ValueError(f"Ungültige Empfänger-Adresse: {to_address}")
        gesperrt = empfaenger_gesperrt(to_address)
        if gesperrt:
            raise ValueError(gesperrt)
        betrag = trx_to_sun(amount) if symbol == "TRX" else usdt_to_raw(amount)
        if betrag <= 0:
            raise ValueError(f"Ungültiger Betrag: {amount} {symbol}")
        return von, betrag
    
    def _guthaben_pruefen(self, symbol: str, von: str, betrag: int) -> int:
        """Prüft das Guthaben ohne die Gebühr, gibt den TRX-Saldo in SUN zurück."""
        if symbol == "USDT":
            usdt = self.client.get_usdt_balance(von)
            if usdt < betrag:
                raise ValueError(
                    f"Unzureichender USDT-Saldo: {raw_to_usdt(usdt):.6f} USDT "
                    f"(benötigt: {raw_to_usdt(betrag):.6f} USDT)"
                )
        trx = self.client.get_trx_balance(von)
        if symbol == "TRX" and trx < betrag:
            raise ValueError(
                f"Unzureichender Saldo: {sun_to_trx(trx):.6f} TRX "
                f"(benötigt: {sun_to_trx(betrag):.6f} TRX)"
            )
        # Ohne gestakte Energie kostet ein USDT-Transfer real ca. 13–30 TRX,
        # daher konservativ 30 TRX als Mindestreserve verlangen
        if symbol == "USDT" and trx < trx_to_sun(USDT_RESERVE_TRX):
            raise ValueError(
                f"Unzureichender TRX-Saldo für Gas: {sun_to_trx(trx):.6f} TRX. "
                f"Ein USDT-Transfer (TRC-20) kostet ohne gestakte Energie "
                f"typischerweise ~13–30 TRX an Energie/Bandbreite – "
                f"bitte mindestens 30 TRX auf der Absender-Adresse bereithalten."
            )
        return trx
    
    def _gebuehr(self, symbol: str, von: str, an: str, betrag: int) -> Tuple[int, List[str]]:
        """Geschätzte Gebühr in SUN und Hinweise zum Empfänger."""
        res = self.client.get_account_resources(von) or {}
        # Bandbreite gilt ganz oder gar nicht, aus Staking oder dem Tageskontingent
        frei = max(res.get("freeNetLimit", 0) - res.get("freeNetUsed", 0),
                   res.get("NetLimit", 0) - res.get("NetUsed", 0))
        groesse = 270 if symbol == "TRX" else 346  # Bytes samt Signatur
        gebuehr = 0 if frei >= groesse else groesse * SUN_JE_BYTE
        
        hinweise = []
        konto = self.client.get_account(an)
        if konto and konto.get("type") == "Contract":
            hinweise.append("Der Empfänger ist ein Vertrag, kein gewöhnliches Konto. "
                            "Bitte nur senden, wenn er Einzahlungen annimmt.")
        if symbol == "TRX":
            if konto is None:
                gebuehr = SUN_NEUES_KONTO
                hinweise.append("Die Empfängeradresse ist noch nicht aktiv. "
                                "Die erste Sendung dorthin kostet rund 1,1 TRX.")
            return gebuehr, hinweise
        
        try:
            energie = self.client.estimate_trc20_energy(von, an, betrag)
        except ConnectionError as e:  # meist gedrosselt: dann gilt die uebliche Obergrenze
            logger.debug(f"Energie nicht schätzbar: {e}")
            energie = 0
        preis = next((p.get("value", 0) for p in self.client.get_chain_parameters() or []
                      if p.get("key") == "getEnergyFee"), 0)
        if not energie or not preis:
            return trx_to_sun(USDT_RESERVE_TRX), hinweise
        eigene = max(0, res.get("EnergyLimit", 0) - res.get("EnergyUsed", 0))
        return gebuehr + max(0, energie - eigene) * preis, hinweise
    
    def _gleiche(self, symbol: str, von: str, an: str, betrag: int) -> List[dict]:
        """Eigene Sendungen mit gleicher Währung, gleichen Adressen und Betrag."""
        return [tx for tx in self._versendet
                if (tx["symbol"], tx["from"], tx["to"], tx["betrag"]) == (symbol, von, an, betrag)]
    
    def _ungeklaert(self, symbol: str, von: str, an: str, betrag: int) -> Optional[dict]:
        """Dieselbe Sendung, falls sie ohne Bestätigung blieb und noch gelten kann."""
        for tx in self._gleiche(symbol, von, an, betrag):
            if tx["unklar"] and self._noch_gueltig(tx):
                return tx
        return None
    
    def _noch_gueltig(self, tx: dict) -> bool:
        """
        Sieht per txID nach und setzt "im_netz". Ist die Sendung abgelaufen, ohne
        ausgeführt zu sein, oder gescheitert, wird sie vergessen (False).
        """
        try:
            # Erst die Zeit, dann nachsehen: Sonst könnte sie dazwischen ausgeführt werden
            abgelaufen = self.client.get_block_time() > tx["ablauf"] + ABLAUF_RESERVE_MS
            fund = self.client.get_transaction(tx["signed"]["txID"])
        except ConnectionError as e:
            logger.debug(f"Sendung nicht prüfbar: {e}")
            return True
        if isinstance(fund, dict) and fund.get("txID"):
            tx["im_netz"] = True
            gescheitert = (fund.get("ret") or [{}])[0].get("contractRet", "SUCCESS") != "SUCCESS"
        else:
            gescheitert = abgelaufen and fund == {}  # {} heißt unbekannt, alles andere ist ein Fehler
        if gescheitert:
            self._versendet.remove(tx)
        return not gescheitert
    
    def _erneut(self, tx: dict) -> dict:
        """Schließt eine ungeklärte Sendung ab, mit derselben Transaktion statt einer zweiten Zahlung."""
        tx_id = tx["signed"]["txID"]
        result = ({"txID": tx_id, "result": {"result": True}} if tx["im_netz"]
                  else self.client.broadcast(tx["signed"], tx["symbol"], neu=False))
        tx["unklar"] = False
        return result
    
    # ──────────────────────────────────────────
    # Transaktions-History
    # ──────────────────────────────────────────
    
    def get_history(self, address: str = None, limit: Optional[int] = 20) -> List[dict]:
        """Gibt die TRX-Transaktions-History zurück."""
        addr = address or self.primary_address
        if not addr:
            raise RuntimeError("Wallet nicht initialisiert")
        return self.client.get_transactions(addr, limit)
    
    def get_usdt_history(self, address: str = None, limit: Optional[int] = 20) -> List[dict]:
        """Gibt die USDT-Transaktions-History zurück."""
        addr = address or self.primary_address
        if not addr:
            raise RuntimeError("Wallet nicht initialisiert")
        return self.client.get_trc20_transactions(addr, limit=limit)
    
    # ──────────────────────────────────────────
    # Netzwerk-Status
    # ──────────────────────────────────────────
    
    def check_connection(self) -> bool:
        """Prüft die Verbindung zum Tron-Netzwerk."""
        return self.client.is_connected()
    
    def get_block_height(self) -> Optional[int]:
        """Gibt die aktuelle Blockhöhe zurück."""
        return self.client.get_block_height()
    
    # ──────────────────────────────────────────
    # Cleanup
    # ──────────────────────────────────────────
    
    def close(self):
        """Schließt Verbindungen und löscht sensible Daten."""
        self.client.close()
        # Sensible Daten überschreiben
        if self._seed:
            self._seed = b"\x00" * len(self._seed)
        self._seed = None
        self._mnemonic = None
        for info in self._addresses.values():
            if info.get("privkey"):
                info["privkey"] = b"\x00" * len(info["privkey"])
        self._addresses.clear()
    
    def __enter__(self):
        return self
    
    def __exit__(self, *args):
        self.close()
    
    def __repr__(self):
        status = "initialized" if self.is_initialized else "not initialized"
        addr = self.primary_address or "N/A"
        return f"TronWallet({status}, address={addr}, network={self.network['name']})"
