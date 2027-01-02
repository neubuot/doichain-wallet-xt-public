"""
Doichain Wallet – Hauptklasse.

Vereint Seed-Management, ElectrumX-Verbindung und Transaktionserstellung
zu einem vollständigen SPV-Wallet für Doichain.

Funktionen:
- Wallet erstellen / wiederherstellen (BIP-39 Seed)
- Empfangsadressen generieren
- Saldo abfragen
- DOI senden
- Transaktionshistorie

v0.9.5-Robustheitsfixes:
  * GAP_LIMIT auf 50 erhöht (Change-Chain darf grosse Lücken haben).
  * discover_addresses() trennt jetzt Netzwerk-Fehler von "Adresse leer":
    transiente Fehler führen zu Retry, dauerhafte zu Abbruch mit Warnung –
    nicht mehr stillschweigend zu falscher Index-Beendigung.
  * _balance_cache wird nach jedem send() für die verbrauchten UTXO-Adressen
    und die neue Change-Adresse invalidiert.
  * Fehler bei Saldo-/UTXO-Abfragen werden propagiert (nicht mehr stumm
    als 0 verbucht).
  * send() registriert die neue Change-Adresse direkt in _known_addresses
    und aktualisiert nur die Caches der betroffenen Adressen – KEIN voller
    GAP_LIMIT-Scan mehr pro Send (discover_addresses() bleibt für
    connect()/explizite Aufrufe verfügbar).
  * get_state()/set_state() ermöglichen Persistenz der Indizes über
    Wallet-Neustarts hinweg (via separater state-Datei im wallet_manager).
"""

import logging
import threading
import time
from typing import Optional

from .doichain_network import MAINNET
from .fehler import VersandUnklar
from .seed_manager import SeedManager
from .electrumx_client import ElectrumXClient
from .transaction import FEE_PER_BYTE, UTXO, NichtGenug, Transaction, build_transaction, lies_transaktion
from .crypto_utils import (
    address_to_script_pubkey,
    bech32_decode_segwit,
    pubkey_to_address,
    validate_address,
    satoshi_to_doi,
    doi_to_satoshi,
)

logger = logging.getLogger(__name__)


def empfaenger_gesperrt(addr: str, bech32_hrp: str = MAINNET["bech32_hrp"]) -> Optional[str]:
    """
    Meldung für gültige Adressen, an die nicht gesendet werden darf, sonst None.

    Taproot (dc1p) ist auf der Doichain nicht aktiv. Ausgänge mit
    Witness-Version 1 und höher darf deshalb jeder Miner ohne Signatur ausgeben.
    """
    version, _ = bech32_decode_segwit(bech32_hrp, (addr or "").strip())
    if version:
        return ("An diese Adressart (Taproot, dc1p und neuer) kann nicht gesendet werden. Sie ist "
                "auf der Doichain noch nicht aktiv, der Betrag wäre dort nicht geschützt. "
                "Bitte den Empfänger um eine Adresse, die mit N, M oder dc1q beginnt.")
    return None


class DoiWallet:
    """
    Doichain SPV Wallet.

    Verwaltet Schlüssel, verbindet sich mit ElectrumX-Servern
    und ermöglicht das Senden/Empfangen von DOI.
    """

    # Aufeinanderfolgende leere Adressen, nach denen die Discovery abbricht.
    # Für die Change-Chain ist eine grosse Marge sinnvoll, weil ungewohnte
    # Nutzungsmuster (lange Pausen zwischen Sends, exakte Beträge ohne
    # Change-Output, etc.) grössere Lücken erzeugen können.
    GAP_LIMIT = 50

    # v0.9.9: Gap fuer die Tiefensuche. Wird automatisch benutzt, wenn keine
    # State-Datei vorlag (Neuinstallation, verlorene .state.json), damit
    # Adressen gefunden werden, die aeltere Versionen (0.9.5 bis 0.9.8) wegen
    # des Index-Fehlers (siehe discover_addresses) ab Index 50 vergeben haben.
    DEEP_GAP_LIMIT = 120

    # Wie oft eine einzelne Adressabfrage bei transientem Netzwerkfehler
    # erneut versucht wird, bevor sie als endgültig fehlgeschlagen gilt.
    DISCOVER_RETRY = 2

    # Bestaetigungen, ab denen geschuerfte DOI ausgegeben werden duerfen
    COINBASE_REIFE = 100

    # So lange (Sekunden) gilt eine Sendung ohne Antwort als ungeklaert,
    # solange der Server sie nicht kennt
    UNGEKLAERT_SEK = 600

    # Gebuehr in DOI, ab der die Oberflaeche ausdruecklich nachfragt
    GEBUEHR_HOCH = 0.1

    def __init__(self, network: Optional[dict] = None):
        self.network = network or MAINNET
        self.seed_manager = SeedManager(self.network)
        self.electrum: Optional[ElectrumXClient] = None

        # Adress-Tracking
        self._receive_index = 0    # Nächster freier Empfangsindex
        self._change_index = 0     # Nächster freier Wechselgeldindex
        self._known_addresses: dict[str, dict] = {}  # address → keypair info
        self._utxo_cache: dict[str, list] = {}        # address → UTXOs
        self._balance_cache: dict[str, dict] = {}     # address → balance
        self.last_history_complete: bool = True       # v0.9.8: siehe get_history()
        self.last_history_errors: int = 0
        self._last_discover_iso: Optional[str] = None
        # v0.9.9
        self._deep_scan_pending: bool = False         # naechste Discovery mit DEEP_GAP_LIMIT
        self._max_used: dict[int, Optional[int]] = {0: None, 1: None}  # je Kette
        self._watch: set[str] = set()                 # Adressen, die bei Saldo/UTXO/History abgefragt werden
        self._discovered: bool = False                # vollstaendige Discovery gelaufen
        self._receive_floor = 0                       # hoechster ausgegebener Index + 1, bleibt gespeichert
        self._change_floor = 0
        # v0.9.15
        self._deep_scan_done = False                  # Tiefensuche einmal vollstaendig gelaufen
        self._suche_offen = False                     # normale Suche abgebrochen, Saldo evtl. zu niedrig
        self._nachsuche_lock = threading.Lock()
        self._vorgaenger: dict[str, tuple] = {}       # tx_hash → geprueft durch lies_transaktion()
        self._utxos_unvollstaendig = False
        self._ungeklaert: dict[tuple, tuple] = {}     # (Empfaenger, Satoshi) → (Zeit, Ergebnis, Adressen)
        self._zugesagt: set[tuple] = set()            # Vorschau hat "wird nur wiederholt" angezeigt
        self._abgelehnt: dict[tuple, dict] = {}       # (Empfaenger, Satoshi) → {txid: Eingaenge}
        self._gewarnt: dict[tuple, set] = {}          # davon in der letzten Vorschau genannt
        self._beobachtet_bis = 0                      # Empfangsindex aus einer Datei vor 0.9.15

    # ========================================================
    # Wallet erstellen / wiederherstellen
    # ========================================================

    def create(self, strength: int = 256, passphrase: str = "") -> str:
        """Erstellt ein neues Wallet mit einer frischen Seed-Phrase."""
        mnemonic = SeedManager.generate_mnemonic(strength)
        self.seed_manager.from_mnemonic(mnemonic, passphrase)
        self._derive_initial_addresses()
        return mnemonic

    def restore(self, mnemonic: str, passphrase: str = "") -> "DoiWallet":
        """Stellt ein Wallet aus einer Seed-Phrase wieder her."""
        self.seed_manager.from_mnemonic(mnemonic, passphrase)
        self._derive_initial_addresses()
        return self

    def _derive_initial_addresses(self, count: int = 5):
        """Leitet die initialen Adressen ab."""
        for i in range(count):
            self._register_keypair(i, change=0)
            self._register_keypair(i, change=1)
        self._receive_index = max(self._receive_index, count)
        self._change_index = max(self._change_index, count)

    def _register_keypair(self, index: int, change: int = 0) -> dict:
        """Leitet ein Schlüsselpaar ab und registriert die Adresse."""
        keypair = self.seed_manager.get_keypair(index=index, change=change)
        self._known_addresses[keypair["address"]] = keypair
        return keypair

    # ========================================================
    # State-Persistenz (Indizes über Restart hinweg)
    # ========================================================

    def get_state(self) -> dict:
        """
        Liefert den persistierbaren Zustand des Wallets.

        Wird vom WalletManager nach jedem send() / discover_addresses()
        in eine separate .state.json-Datei neben wallet.dat geschrieben.
        """
        return {
            "version": 1,
            "network": self.network.get("name", "doichain-mainnet"),
            "receive_index": self._receive_index,
            "change_index": self._change_index,
            "receive_floor": self._receive_floor,
            "change_floor": self._change_floor,
            "beobachtet_bis": self._beobachtet_bis,
            "deep_scan_done": self._deep_scan_done,
            "last_discover": self._last_discover_iso,
        }

    def set_state(self, state: dict):
        """
        Stellt einen zuvor persistierten Zustand wieder her.

        Indizes werden auf das Maximum aus aktuellem Stand und State-Datei
        gesetzt – ein versehentlicher Rückschritt wird so vermieden.
        Adressen bis zu den neuen Indizes werden direkt registriert,
        damit auch ohne Live-Discovery alle Salden abgefragt werden können.
        """
        if not isinstance(state, dict):
            return

        if state.get("network") and state["network"] != self.network.get("name"):
            logger.warning(
                "State-Datei gehört zu Netzwerk %r, aktuelles Netzwerk ist %r – ignoriert.",
                state.get("network"), self.network.get("name"),
            )
            return

        self._receive_floor = max(self._receive_floor, int(state.get("receive_floor", 0)))
        self._change_floor = max(self._change_floor, int(state.get("change_floor", 0)))
        self._deep_scan_done = state.get("deep_scan_done") is True
        # Aeltere Dateien trennen nicht, was ausgegeben und was nur abgeleitet ist.
        # Solche Adressen beobachten, aber nicht als ausgegeben behandeln.
        self._beobachtet_bis = max(self._beobachtet_bis, int(
            state.get("beobachtet_bis", 0) if "receive_floor" in state else state.get("receive_index", 0)))
        new_receive = max(self._receive_index, self._receive_floor, int(state.get("receive_index", 0)))
        new_change = max(self._change_index, self._change_floor, int(state.get("change_index", 0)))

        # Alle Adressen bis zu den gespeicherten Indizes vorab ableiten,
        # damit Saldo-Aggregation auch ohne erneute Discovery vollständig ist.
        for i in range(max(new_receive, self._beobachtet_bis)):
            self._register_keypair(i, change=0)
        for i in range(new_change):
            self._register_keypair(i, change=1)

        self._receive_index = new_receive
        self._change_index = new_change
        self._last_discover_iso = state.get("last_discover")

    # ========================================================
    # Adressen
    # ========================================================

    def get_new_receive_address(self) -> str:
        """Gibt eine neue, unbenutzte Empfangsadresse zurück."""
        keypair = self._register_keypair(self._receive_index, change=0)
        self._receive_index += 1
        self._receive_floor = max(self._receive_floor, self._receive_index)
        self._watch.add(keypair["address"])
        return keypair["address"]

    def empfangsadresse(self) -> tuple[str, int]:
        """
        Zuletzt ausgegebene, noch unbenutzte Empfangsadresse und ihr Index.
        Ist sie benutzt oder gab es noch keine, wird eine neue ausgegeben.
        """
        index = self._receive_floor - 1
        if index < 0 and not self._discovered:
            index = 0  # vor der Suche ist der naechste freie Index unbekannt
        if index >= 0:
            adresse = self.seed_manager.get_receive_address(index)
            if not self._known_addresses.get(adresse, {}).get("used"):
                return adresse, index
        adresse = self.get_new_receive_address()
        return adresse, self._known_addresses[adresse]["index"]

    def get_new_change_address(self) -> str:
        """Gibt eine neue Wechselgeld-Adresse zurück."""
        keypair = self.seed_manager.get_keypair(index=self._change_index, change=1)
        self._wechselgeld_vergeben(keypair)
        return keypair["address"]

    def _wechselgeld_vergeben(self, keypair: dict):
        """Registriert eine Wechselgeld-Adresse und gibt sie nicht noch einmal aus."""
        self._known_addresses[keypair["address"]] = keypair
        self._change_floor = max(self._change_floor, keypair["index"] + 1)
        self._change_index = max(self._change_index, self._change_floor)
        self._watch.add(keypair["address"])

    def get_all_addresses(self) -> list[str]:
        """Gibt alle bekannten Adressen zurück."""
        return list(self._known_addresses.keys())

    def get_receive_addresses(self) -> list[str]:
        """Gibt alle Empfangsadressen zurück."""
        return [
            addr for addr, info in self._known_addresses.items()
            if info["change"] == 0
        ]

    def get_change_addresses(self) -> list[str]:
        """Gibt alle Wechselgeld-Adressen zurück."""
        return [
            addr for addr, info in self._known_addresses.items()
            if info["change"] == 1
        ]

    # ========================================================
    # ElectrumX-Verbindung
    # ========================================================

    def connect(self, host: Optional[str] = None, port: Optional[int] = None) -> bool:
        """Verbindet zum ElectrumX-Server und entdeckt benutzte Adressen."""
        self.electrum = ElectrumXClient(host=host, port=port, network=self.network)
        connected = self.electrum.connect()
        if connected:
            try:
                self.discover_addresses()
            except Exception as e:
                self._suche_offen = not self._discovered
                logger.warning("Discovery beim Connect fehlgeschlagen: %s", e)
        return connected

    def disconnect(self):
        """Trennt die ElectrumX-Verbindung."""
        if self.electrum:
            self.electrum.disconnect()
            self.electrum = None

    def _ensure_connected(self):
        """
        Stellt sicher, dass eine Verbindung besteht, und verbindet nach einem
        Abbruch (Standby, Netzwechsel) neu. Vorher blieb das Wallet bis zum
        Neustart getrennt. War die Adresssuche noch nicht vollstaendig, wird
        sie nach dem Wiederverbinden nachgeholt.
        """
        if not self.electrum:
            raise ConnectionError(
                "Nicht mit ElectrumX verbunden. "
                "Zuerst wallet.connect() aufrufen."
            )
        if self.electrum.is_connected:
            return
        if not self.electrum.connect():
            raise ConnectionError("Kein ElectrumX-Server erreichbar.")
        if not self._discovered:
            self.discover_addresses()

    def _query_history_with_retry(self, address: str):
        """
        Fragt die History einer Adresse ab und unterscheidet sauber zwischen
        'leer' (definitiv keine Transaktionen) und 'Fehler' (vorübergehender
        Netzwerk-/Serverproblem). Bei Fehlern wird DISCOVER_RETRY-mal neu
        versucht. Erst dann fliegt die Exception raus.

        Returns:
            list (eventuell leer) bei Erfolg.

        Raises:
            ConnectionError / RuntimeError bei dauerhaftem Fehler.
        """
        last_err = None
        for attempt in range(self.DISCOVER_RETRY + 1):
            try:
                return self.electrum.get_history(address)
            except (ConnectionError, RuntimeError) as e:
                last_err = e
                if attempt < self.DISCOVER_RETRY:
                    time.sleep(0.3 * (attempt + 1))
                    continue
                raise
        raise last_err if last_err else RuntimeError("History-Abfrage fehlgeschlagen")

    def discover_addresses(self, gap_limit: Optional[int] = None) -> dict:
        """
        Entdeckt benutzte Adressen per Gap-Limit-Scan.

        Scannt Empfangs- und Wechselgeld-Adressen, bis GAP_LIMIT
        aufeinanderfolgende leere Adressen gefunden werden. Netzwerk-Fehler
        werden NICHT als "leer" gezählt: bei Fehlern wird je Adresse mehrfach
        nachgefasst, und wenn sie weiter nicht beantwortet werden kann, bricht
        die Discovery für diese Chain mit einer Warnung ab statt vorzeitig
        die Indizes zu beenden.

        Args:
            gap_limit: Optional anderer Gap-Limit-Wert (default: self.GAP_LIMIT).

        Returns:
            Diagnose-Dict:
              {
                "gap_limit": int,
                "receive": {"scanned": int, "with_history": int,
                            "max_used_index": int|None, "errors": int,
                            "completed": bool},
                "change":  {... gleiche Felder ...},
                "known_addresses_total": int,
                "duration_sec": float,
              }
        """
        self._ensure_connected()
        from datetime import datetime, timezone

        if gap_limit:
            gl = gap_limit
        elif self._deep_scan_pending:
            gl = self.DEEP_GAP_LIMIT
        else:
            gl = self.GAP_LIMIT
        t0 = time.monotonic()
        diag = {"gap_limit": gl, "receive": {}, "change": {}}
        # Ableiten kostet rund 30 ms, bekannte Schluessel nicht noch einmal rechnen
        bekannt = {(kp.get("change"), kp.get("index")): kp
                   for kp in list(self._known_addresses.values())}

        for change_flag, name in ((0, "receive"), (1, "change")):
            gap = 0
            index = 0
            scanned = 0
            with_history = 0
            max_used: Optional[int] = None
            errors = 0
            completed = True
            # v0.9.9: mindestens bis zum gespeicherten "naechsten Index" scannen
            # (plus Gap dahinter). Die Versionen 0.9.5 bis 0.9.8 setzten diesen
            # Index nach der Discovery auf max_used + 1 + GAP_LIMIT statt auf
            # max_used + 1. Wechselgeld und neue Empfangsadressen lagen dadurch
            # ab Index 50, und eine Discovery mit frischem State brach nach 50
            # leeren Adressen ab, bevor sie dort ankam. Guthaben war dann
            # unsichtbar, obwohl der Seed es besitzt.
            min_scan = self._receive_index if change_flag == 0 else self._change_index

            # <= : der gespeicherte "naechste" Index kann bereits benutzt sein
            while gap < gl or index <= min_scan:
                keypair = (bekannt.get((change_flag, index))
                           or self.seed_manager.get_keypair(index=index, change=change_flag))
                addr = keypair["address"]
                if addr not in self._known_addresses:
                    self._known_addresses[addr] = keypair

                try:
                    history = self._query_history_with_retry(addr)
                except (ConnectionError, RuntimeError) as e:
                    # Echter Netzwerkfehler – nicht als "leer" werten.
                    errors += 1
                    logger.warning(
                        "Discovery: dauerhafter Fehler bei %s (index=%d, chain=%s): %s",
                        addr, index, name, e
                    )
                    completed = False
                    break

                scanned += 1
                if history:
                    gap = 0
                    with_history += 1
                    max_used = index
                    self._known_addresses[addr]["used"] = True
                else:
                    gap += 1
                    self._known_addresses[addr].setdefault("used", False)
                index += 1

            diag[name] = {
                "scanned": scanned,
                "with_history": with_history,
                "max_used_index": max_used,
                "errors": errors,
                "completed": completed,
            }

            # Indizes nur dann hochziehen, wenn die Discovery komplett durchlief
            # ODER eine später benutzte Adresse gesehen wurde. Im Fehlerfall
            # behalten wir den vorherigen Stand, statt einen zu kleinen Index
            # zu schreiben (der eine bereits benutzte Change-Adresse erneut
            # ausspucken würde).
            if completed or max_used is not None:
                previous = self._max_used.get(change_flag)
                self._max_used[change_flag] = (
                    max_used if completed or previous is None else max(previous, max_used))
            if completed:
                # v0.9.9: naechster freier Index = letzter benutzter + 1. Alle
                # Indizes darueber wurden soeben als leer verifiziert (min_scan
                # plus Gap), ein aufgeblaehter Index aus alten State-Dateien darf
                # deshalb zurueckgesetzt werden. Bereits ausgegebene Adressen
                # (Floor) werden nicht erneut vergeben.
                target = (max_used + 1) if max_used is not None else 0
                if change_flag == 0:
                    self._receive_index = max(target, self._receive_floor)
                else:
                    self._change_index = max(target, self._change_floor)
            elif max_used is not None:
                bumped = max_used + 1
                if change_flag == 0:
                    self._receive_index = max(self._receive_index, bumped)
                else:
                    self._change_index = max(self._change_index, bumped)

        # Abgebrochene Suche: Tiefensuche beim naechsten Mal nachholen
        if diag["receive"]["completed"] and diag["change"]["completed"]:
            self._discovered = True
            if gl >= self.DEEP_GAP_LIMIT:
                self._deep_scan_pending = False
                self._deep_scan_done = True
        self._suche_offen = not self._discovered
        self._rebuild_watch()
        diag["known_addresses_total"] = len(self._known_addresses)
        diag["watched_addresses"] = len(self._watch)
        diag["duration_sec"] = round(time.monotonic() - t0, 2)
        self._last_discover_iso = datetime.now(timezone.utc).isoformat()
        logger.info("Discovery fertig: %s", diag)
        return diag

    @property
    def nachsuche_noetig(self) -> bool:
        """Ist die normale Suche unvollstaendig oder steht die Tiefensuche noch aus?"""
        return not (self._discovered and self._deep_scan_done)

    def nachsuche(self) -> bool:
        """
        Holt eine abgebrochene Suche und die einmalige Tiefensuche nach.
        Blockiert, gehoert in den Hintergrund nach der ersten Saldoanzeige.

        Returns:
            True, wenn danach bisher unbekannte benutzte Adressen da sind.
        """
        def benutzte():
            return {a for a, kp in list(self._known_addresses.items()) if kp.get("used")}

        if not self._nachsuche_lock.acquire(blocking=False):
            return False  # laeuft schon
        vorher = benutzte()
        try:
            if not self._discovered:
                self.discover_addresses()
            if self._discovered and not self._deep_scan_done:
                self.discover_addresses(gap_limit=self.DEEP_GAP_LIMIT)
        except (ConnectionError, RuntimeError) as e:
            logger.warning("Nachsuche abgebrochen: %s", e)
        finally:
            self._nachsuche_lock.release()
        return bool(benutzte() - vorher)

    def _rebuild_watch(self):
        """
        v0.9.9: Legt fest, welche bekannten Adressen bei Saldo-, UTXO- und
        History-Abfragen beruecksichtigt werden: alle mit Historie, alle im
        normalen Fenster (bis letzter benutzter Index plus GAP_LIMIT) und alle
        ausgegebenen. Reine Scan-Adressen der Tiefensuche ohne
        Historie werden nicht bei jedem Refresh erneut abgefragt.
        """
        watch = set()
        for addr, kp in list(self._known_addresses.items()):
            chain = int(kp.get("change", 0))
            idx = int(kp.get("index", 0))
            mu = self._max_used.get(chain)
            window_end = max((mu if mu is not None else -1) + self.GAP_LIMIT,
                             (self._change_floor if chain else
                              max(self._receive_floor, self._beobachtet_bis)) - 1)
            if kp.get("used") or idx <= window_end:
                watch.add(addr)
        # In dieser Sitzung ausgegebene Adressen bleiben beobachtet
        # (werden in get_new_*_address zusaetzlich eingetragen).
        self._watch = watch | (self._watch & set(self._known_addresses))

    def _active_addresses(self) -> list[str]:
        """Adressen fuer Netzwerkabfragen (siehe _rebuild_watch)."""
        if not self._watch:
            return list(self._known_addresses)
        # Kopie: andere Threads koennen waehrenddessen Adressen registrieren
        return [a for a in list(self._known_addresses) if a in self._watch]

    # ========================================================
    # Saldo & UTXOs
    # ========================================================

    def get_balance(self, force_refresh: bool = False) -> dict:
        """
        Gibt den Gesamtsaldo des Wallets zurück.

        Args:
            force_refresh: Cache umgehen und direkt abfragen.

        Returns:
            Dict mit confirmed, unconfirmed, total (Satoshis),
            confirmed_doi/unconfirmed_doi/total_doi (DOI),
            sowie 'stale_addresses' (Adressen, deren Saldo wegen
            eines Abfragefehlers gerade NICHT angezeigt werden konnte).
        """
        self._ensure_connected()

        total_confirmed = 0
        total_unconfirmed = 0
        stale_addresses: list[str] = []      # Abfrage fehlgeschlagen, Cache-Wert verwendet
        unknown_addresses: list[str] = []    # Abfrage fehlgeschlagen, kein Cache-Wert
        aborted = False

        for address in self._active_addresses():
            need_query = force_refresh or address not in self._balance_cache
            if need_query and not aborted:
                try:
                    self._balance_cache[address] = self.electrum.get_balance(address)
                except (ConnectionError, RuntimeError) as e:
                    # WICHTIG: Fehler nicht als 0 werten. v0.9.8: statt die
                    # Adresse komplett aus der Summe zu werfen, wird der letzte
                    # bekannte Cache-Wert weiterverwendet und die Adresse als
                    # "stale" gemeldet. Vorher zeigte das Dashboard nach einem
                    # Verbindungsabbruch 0 DOI, obwohl der Saldo bekannt war.
                    logger.warning("Saldo-Abfrage für %s fehlgeschlagen: %s", address, e)
                    stale_addresses.append(address)
                    # Verbindung weg? Dann nicht fuer jede weitere Adresse
                    # in den Reconnect-Timeout laufen (bis zu 10 s je Adresse).
                    if not self.electrum or not self.electrum.is_connected:
                        aborted = True
            elif need_query and aborted:
                stale_addresses.append(address)

            bal = self._balance_cache.get(address)
            if bal is None:
                if address in stale_addresses:
                    unknown_addresses.append(address)
                continue
            total_confirmed += bal.get("confirmed", 0)
            total_unconfirmed += bal.get("unconfirmed", 0)
            if bal.get("confirmed") or bal.get("unconfirmed"):
                self._known_addresses[address]["used"] = True

        total = total_confirmed + total_unconfirmed
        return {
            "confirmed": total_confirmed,
            "unconfirmed": total_unconfirmed,
            "total": total,
            "confirmed_doi": satoshi_to_doi(total_confirmed),
            "unconfirmed_doi": satoshi_to_doi(total_unconfirmed),
            "total_doi": satoshi_to_doi(total),
            "stale_addresses": stale_addresses,
            "unknown_addresses": unknown_addresses,
            # True nur, wenn jede Adresse frisch beantwortet wurde und die
            # Adresssuche nicht abgebrochen ist (siehe nachsuche)
            "complete": not stale_addresses and not self._suche_offen,
        }

    def get_address_balance(self, address: str) -> dict:
        """Gibt den Saldo einer einzelnen Adresse zurück."""
        self._ensure_connected()
        balance = self.electrum.get_balance(address)
        self._balance_cache[address] = balance
        return {
            **balance,
            "doi": satoshi_to_doi(balance["total"]),
        }

    def validate_unconfirmed(self) -> dict:
        """
        Prüft, ob alle gecachten 'unbestätigten' Salden noch Server-Realität sind.

        Hintergrund: Bei DOI können Mempool-TXs aus drei Gründen 'verschwinden':
          1. Sie wurden in einem Block bestätigt (häufigste Fall).
          2. Sie wurden vom Server-Mempool evictet (Hashpower-Crash → langer Stau).
          3. Sie wurden ersetzt (RBF).
        In all diesen Fällen meldet der Server ab sofort unconfirmed=0, aber
        unser lokaler Cache hält den alten Wert. Diese Methode entdeckt das.

        Nur Adressen mit cached unconfirmed != 0 werden tatsächlich abgefragt –
        das sind in der Praxis wenige Adressen, die Methode ist also günstig.

        Returns: Diagnose-Dict
            {
              'checked':     int   # Wie viele Adressen mit cached unconfirmed wurden geprüft
              'invalidated': int   # Wie viele davon waren stale → Cache aktualisiert
              'errors':      int   # Wie viele konnten nicht abgefragt werden
              'addresses':   list  # Liste der invalidierten Adressen (für Logging)
            }
        """
        result = {"checked": 0, "invalidated": 0, "errors": 0, "addresses": []}
        if not self.electrum:
            return result

        for addr, cached in list(self._balance_cache.items()):
            if cached.get("unconfirmed", 0) == 0:
                continue
            result["checked"] += 1
            try:
                fresh = self.electrum.get_balance(addr)
            except (ConnectionError, RuntimeError) as e:
                logger.warning("validate_unconfirmed: %s fehlgeschlagen: %s", addr, e)
                result["errors"] += 1
                continue
            if fresh.get("unconfirmed", 0) != cached.get("unconfirmed", 0):
                self._balance_cache[addr] = fresh
                result["invalidated"] += 1
                result["addresses"].append(addr)
                logger.info(
                    "validate_unconfirmed: %s aktualisiert "
                    "(cached unconfirmed=%s → server=%s)",
                    addr, cached.get("unconfirmed"), fresh.get("unconfirmed")
                )
        return result

    def get_utxos(self, force_refresh: bool = False) -> list:
        """Gibt alle UTXOs des Wallets zurück."""
        self._ensure_connected()
        all_utxos = []
        self._utxos_unvollstaendig = False

        for address in self._active_addresses():
            if force_refresh or address not in self._utxo_cache:
                try:
                    self._utxo_cache[address] = self.electrum.get_utxos(address)
                except (ConnectionError, RuntimeError) as e:
                    logger.warning("UTXO-Abfrage für %s fehlgeschlagen: %s", address, e)
                    self._utxos_unvollstaendig = True
                    continue

            for raw in self._utxo_cache.get(address, []):
                if raw["value"] == 0:
                    continue  # wertlos, darf den Versand aber nicht stoeren
                all_utxos.append(UTXO(
                    tx_hash=raw["tx_hash"],
                    tx_pos=raw["tx_pos"],
                    value=raw["value"],
                    address=address,
                    height=raw.get("height", 0),
                ))

        return all_utxos

    def _invalidate_caches_for(self, addresses):
        """Löscht Cache-Einträge für die übergebenen Adressen."""
        for a in addresses:
            self._balance_cache.pop(a, None)
            self._utxo_cache.pop(a, None)

    def _refresh_addresses(self, addresses):
        """
        Aktualisiert Saldo- und UTXO-Cache gezielt für einzelne Adressen.

        Deutlich günstiger als eine volle Discovery (kein GAP_LIMIT-Scan,
        nur zwei Abfragen pro betroffener Adresse). Fehler sind hier nicht
        kritisch: der Cache-Eintrag bleibt dann einfach leer und wird bei
        der nächsten Abfrage nachgeladen.
        """
        for addr in addresses:
            try:
                self._balance_cache[addr] = self.electrum.get_balance(addr)
                self._utxo_cache[addr] = self.electrum.get_utxos(addr)
            except Exception as e:  # darf eine gelungene Sendung nie als Fehler erscheinen lassen
                logger.warning(
                    "Cache-Refresh für %s fehlgeschlagen (nicht kritisch): %s",
                    addr, e,
                )

    # ========================================================
    # Senden
    # ========================================================

    def _pruefe_auftrag(self, recipient: str, amount_doi: float) -> int:
        """Prüft Empfänger und Betrag, liefert den Betrag in Satoshis."""
        # Adresse validieren (Legacy P2PKH, P2SH und SegWit Bech32).
        # WICHTIG: expected_version auf die Doichain-Versionen einschränken,
        # damit Bitcoin-/Fremd-Chain-Adressen abgelehnt werden (sonst wären
        # die Coins unwiederbringlich verloren).
        allowed_versions = (self.network["pubkey_hash"], self.network["script_hash"])
        hrp = self.network.get("bech32_hrp", "dc")
        if not validate_address(recipient, expected_version=allowed_versions, bech32_hrp=hrp):
            raise ValueError(
                f"Ungültige oder netzwerkfremde Empfängeradresse: {recipient}"
            )
        gesperrt = empfaenger_gesperrt(recipient, hrp)
        if gesperrt:
            raise ValueError(gesperrt)

        # Betrag umrechnen
        amount_sat = doi_to_satoshi(amount_doi)
        if amount_sat <= 0:
            raise ValueError(f"Ungültiger Betrag: {amount_doi} DOI")

        if amount_sat < self.network["dust_threshold"]:
            raise ValueError(
                f"Betrag unter Dust-Threshold: {amount_doi} DOI "
                f"(Minimum: {satoshi_to_doi(self.network['dust_threshold'])} DOI)"
            )
        return amount_sat

    def _selbst_gesendet(self, eingaenge: list) -> bool:
        """Sind alle Eingänge einer Transaktion mit eigenen Schlüsseln signiert (P2PKH)?"""
        for _, script in eingaenge:
            # <Länge> Signatur <33> öffentlicher Schlüssel
            if len(script) < 35 or script[0] + 35 != len(script) or script[-34] != 33:
                return False
            if pubkey_to_address(script[-33:], self.network["pubkey_hash"]) not in self._known_addresses:
                return False
        return True

    def _unbrauchbare(self, utxos: list[UTXO]) -> list[UTXO]:
        """
        Prüft Eingänge anhand ihrer Vorgänger-Transaktion, statt dem Server zu
        glauben: Die Signatur deckt den Betrag nicht ab, ein zu klein gemeldeter
        Eingang ginge sonst als Gebühr verloren.

        Returns:
            Eingänge, die (noch) nicht ausgegeben werden dürfen: Namen,
            unreife geschürfte DOI, fremde unbestätigte und nicht prüfbare.

        Raises:
            ValueError: Wenn der Server falsche Angaben macht.
        """
        # Über den Hash geprüfte Transaktionen ändern sich nie, sie bleiben gemerkt
        fehlt = list({u.tx_hash for u in utxos} - self._vorgaenger.keys())
        if fehlt:
            for tx_hash, roh in zip(fehlt, self.electrum.get_raw_transactions(fehlt)):
                if roh is not None:
                    self._vorgaenger[tx_hash] = lies_transaktion(roh, tx_hash)

        tip = None
        unbrauchbar = []
        for u in utxos:
            if u.tx_hash not in self._vorgaenger:
                logger.warning("Vorgänger-Transaktion %s nicht abrufbar", u.tx_hash)
                unbrauchbar.append(u)
                continue
            eingaenge, ausgaenge = self._vorgaenger[u.tx_hash]
            if u.tx_pos >= len(ausgaenge) or ausgaenge[u.tx_pos][0] != u.value:
                raise ValueError("Der DOI-Server meldet einen falschen Betrag für einen Eingang. "
                                 "Es wurde nichts gesendet.")
            if ausgaenge[u.tx_pos][1] != address_to_script_pubkey(u.address):
                unbrauchbar.append(u)  # Name auf der Adresse oder fremdes Skript
            elif eingaenge[0][0] == b"\x00" * 32 + b"\xff" * 4:  # Coinbase
                if tip is None:
                    tip = (self.electrum.get_tip() or {}).get("height", 0)
                if u.height <= 0 or tip - u.height + 1 < self.COINBASE_REIFE:
                    unbrauchbar.append(u)
            elif u.height <= 0 and not self._selbst_gesendet(eingaenge):
                unbrauchbar.append(u)
        return unbrauchbar

    def _plane(self, recipient: str, amount_sat: int, change_address: str,
               fee_per_byte: int) -> Transaction:
        """
        Stellt die Transaktion aus geprüften Eingängen zusammen, noch ohne
        Signatur. Verändert nichts und sendet nichts.
        """
        # Frische UTXOs laden
        utxos = self.get_utxos(force_refresh=True)
        unvollstaendig = self._utxos_unvollstaendig
        ausgelassen = 0
        try:
            if not utxos:
                raise NichtGenug("Keine UTXOs verfügbar. Wallet-Guthaben: 0 DOI")
            while True:
                tx = build_transaction(
                    utxos=utxos,
                    recipient=recipient,
                    amount_satoshi=amount_sat,
                    change_address=change_address,
                    keypairs={u.address: self._known_addresses[u.address]["private_key"] for u in utxos},
                    fee_per_byte=fee_per_byte,
                    dust_threshold=self.network["dust_threshold"],
                    signieren=False,
                )
                # Normal genügt die Auswahl. Ist etwas dabei, das nicht geht,
                # dann gleich alle prüfen statt einen nach dem anderen.
                gewaehlt = utxos if ausgelassen else [i.utxo for i in tx.inputs]
                unbrauchbar = self._unbrauchbare(gewaehlt)
                if not unbrauchbar:
                    return tx
                ausgelassen += sum(u.value for u in unbrauchbar)
                utxos = [u for u in utxos if u not in unbrauchbar]
        except NichtGenug as e:
            if unvollstaendig:
                raise ConnectionError("Netzwerkfehler: Nicht alle Adressen konnten abgefragt werden. "
                                      "Es wurde nichts gesendet.") from e
            if ausgelassen:
                raise ValueError(
                    f"{e}. Weitere {satoshi_to_doi(ausgelassen)} DOI sind gerade nicht verwendbar "
                    "(unbestätigter Eingang, frisch geschürft, Name oder nicht prüfbar)") from e
            raise

    def _ungeklaerte_sendung(self, recipient: str, amount_sat: int) -> tuple[Optional[tuple], bool]:
        """
        Sucht eine gleiche Sendung, auf die keine Antwort kam.

        Returns:
            (Eintrag, angekommen) oder (None, False). Ist sie nach
            UNGEKLAERT_SEK nicht angekommen, darf genau sie wiederholt werden.

        Raises:
            VersandUnklar: Solange offen ist, ob sie noch ankommt.
        """
        eintrag = self._ungeklaert.get((recipient, amount_sat))
        if not eintrag:
            return None, False
        zeit, result, _ = eintrag
        try:
            if self.electrum.get_transaction(result["txid"], False):
                return eintrag, True
        except RuntimeError as e:
            # Nur "kenne ich nicht" zaehlt, nicht "ueberlastet" oder ein anderer Fehler
            if "'code': -5" not in str(e) and "no such" not in str(e).lower():
                raise VersandUnklar(result["txid"], "DOI", f"Der Server gibt keine Auskunft: {e}") from e
        if time.time() - zeit < self.UNGEKLAERT_SEK:
            raise VersandUnklar(result["txid"], "DOI", "Der Server kennt die Sendung noch nicht")
        return eintrag, False

    def _abgelehnte_ohne_gemeinsamen_eingang(self, auftrag: tuple, gewaehlt: set) -> set:
        """Als abgelehnt gemeldete Sendungen, die neben dieser gelten könnten, falls der Server log."""
        return {txid for txid, eingaenge in self._abgelehnt.get(auftrag, {}).items() if not eingaenge & gewaehlt}

    def versand_vorbereiten(self, recipient: str, amount_doi: float,
                            fee_per_byte: int = FEE_PER_BYTE) -> dict:
        """
        Prüft eine Sendung und rechnet die Gebühr aus. Signiert und sendet
        nichts und verbraucht keine Wechselgeld-Adresse.
        """
        self._ensure_connected()
        amount_sat = self._pruefe_auftrag(recipient, amount_doi)
        hinweise, auftrag = [], (recipient, amount_sat)
        alt, angekommen = self._ungeklaerte_sendung(recipient, amount_sat)
        self._zugesagt.discard(auftrag)
        if alt and not angekommen:
            self._zugesagt.add(auftrag)
            fee = alt[1]["fee_sat"]
            eingaenge = {eingang for eingang, _ in lies_transaktion(alt[1]["hex"], alt[1]["txid"])[0]}
        else:
            tx = self._plane(recipient, amount_sat,
                             self.seed_manager.get_change_address(self._change_index), fee_per_byte)
            fee = tx.fee
            if alt:
                hinweise.append(f"Dieselbe Sendung ist schon angekommen ({alt[1]['txid']}). "
                                "Das hier wäre eine zweite Zahlung.")
            eingaenge = {i.utxo.outpoint for i in tx.inputs}
            if any(i.utxo.height <= 0 for i in tx.inputs):
                hinweise.append("Ein Teil stammt aus eigenem, noch unbestätigtem Wechselgeld.")
        # Ohne gemeinsamen Eingang könnten beide gelten, falls der Server gelogen hat
        gewarnt = self._gewarnt[auftrag] = self._abgelehnte_ohne_gemeinsamen_eingang(auftrag, eingaenge)
        if alt and not angekommen:
            hinweise.append("Die vorige Übertragung dieser Sendung ist nicht angekommen. Genau sie wird "
                            + ("wiederholt." if gewarnt else "wiederholt, doppelt gezahlt wird nicht."))
        hinweise += [f"Eine frühere, als abgelehnt gemeldete Sendung ({txid}) kann doch "
                     "angekommen sein. Bitte erst im Explorer nachsehen." for txid in sorted(gewarnt)]
        return {
            "gebuehr": satoshi_to_doi(fee),
            "waehrung": "DOI",
            "geschaetzt": False,
            "hoch": fee > min(doi_to_satoshi(self.GEBUEHR_HOCH), amount_sat),
            "hinweise": hinweise,
            **({"wiederholt": alt[1]["txid"]} if alt and not angekommen else {}),
        }

    def send(
        self,
        recipient: str,
        amount_doi: float,
        fee_per_byte: int = FEE_PER_BYTE,
        dry_run: bool = False,
        max_gebuehr: Optional[float] = None,
    ) -> dict:
        """
        Sendet DOI an eine Empfängeradresse.

        Raises:
            ValueError, ConnectionError: Es wurde nichts gesendet.
            VersandUnklar: Übertragen, aber ohne eindeutige Antwort.
        """
        self._ensure_connected()
        amount_sat = self._pruefe_auftrag(recipient, amount_doi)

        auftrag = (recipient, amount_sat)
        alt, angekommen = (None, False) if dry_run else self._ungeklaerte_sendung(recipient, amount_sat)
        if angekommen and auftrag in self._zugesagt:
            raise ValueError(f"Die Sendung ist inzwischen angekommen ({alt[1]['txid']}). "
                             "Es wurde nichts Neues gesendet.")
        wiederholen = alt is not None and not angekommen
        if wiederholen:
            # Dieselben signierten Bytes: So kann nie doppelt gezahlt werden
            _, result, affected = alt
            fee = result["fee_sat"]
        else:
            # Wechselgeld-Adresse erst vergeben, wenn wirklich signiert wird
            wechselgeld = self.seed_manager.get_keypair(index=self._change_index, change=1)
            change_address = wechselgeld["address"]
            tx = self._plane(recipient, amount_sat, change_address, fee_per_byte)
            fee = tx.fee
            if not dry_run and (self._abgelehnte_ohne_gemeinsamen_eingang(
                    auftrag, {i.utxo.outpoint for i in tx.inputs}) - self._gewarnt.get(auftrag, set())):
                raise ValueError("Die Eingänge haben sich seit der Prüfung geändert. "
                                 "Es wurde nichts gesendet. Bitte die Sendung neu prüfen.")
        if max_gebuehr is not None and fee > doi_to_satoshi(max_gebuehr):
            raise ValueError(f"Die Gebühr ist gestiegen: {satoshi_to_doi(fee)} DOI statt "
                             f"höchstens {max_gebuehr} DOI. Es wurde nichts gesendet.")

        if not wiederholen:
            tx.sign()
            affected = {i.utxo.address for i in tx.inputs} | {change_address}
            result = {
                "recipient": recipient,
                "amount_doi": amount_doi,
                "amount_sat": amount_sat,
                "fee_sat": tx.fee,
                "fee_doi": satoshi_to_doi(tx.fee),
                "size_bytes": tx.size,
                "inputs": len(tx.inputs),
                "outputs": len(tx.outputs),
                "change_address": change_address,
                "hex": tx.serialize_hex(),
                "txid": tx.txid,
            }

            if dry_run:
                result["status"] = "dry_run"
                result["message"] = "Transaktion erstellt aber NICHT gesendet"
                return result
            self._ensure_connected()
            self._wechselgeld_vergeben(wechselgeld)

        # Broadcast
        txid = result["txid"]
        unklar = None
        try:
            antwort = self.electrum.broadcast_transaction(result["hex"])
            if antwort != txid:
                unklar = f"Unerwartete Antwort des Servers: {str(antwort)[:100]}"
        except Exception as e:
            # Nach einem Abbruch sendet der Client dieselbe Transaktion erneut.
            # "Bereits bekannt" heisst dann: der erste Versuch kam an.
            text = str(e).lower()
            if any(s in text for s in ("txn-already", "already known", "already in mempool",
                                       "already in block chain", "already in utxo")):
                pass
            elif isinstance(e, RuntimeError) and not any(
                    s in text for s in ("'code': -102", "'code': -32603")):
                # Echte Ablehnung (nicht: Server ueberlastet oder interner Fehler)
                self._ungeklaert.pop(auftrag, None)
                self._abgelehnt.setdefault(auftrag, {})[txid] = {
                    eingang for eingang, _ in lies_transaktion(result["hex"], txid)[0]}
                result["status"] = "error"
                result["message"] = f"Broadcast fehlgeschlagen: {e}"
                return result
            else:
                unklar = str(e) or type(e).__name__
        if unklar is not None:
            logger.warning("DOI-Sendung %s ohne eindeutige Antwort: %s", txid, unklar)
            self._ungeklaert[auftrag] = (time.time(), result, affected)
            self._invalidate_caches_for(affected)
            raise VersandUnklar(txid, "DOI", unklar)
        self._ungeklaert.pop(auftrag, None)
        self._abgelehnt.pop(auftrag, None)
        self._gewarnt.pop(auftrag, None)
        self._zugesagt.discard(auftrag)
        result["status"] = "broadcast"
        result["message"] = f"Transaktion gesendet: {txid}"

        # ──────────────────────────────────────────
        # Nach erfolgreichem Broadcast:
        # 1) Stale Caches für verbrauchte UTXO-Adressen + neue Change-Adresse
        #    invalidieren, damit die nächste Saldo-Anzeige stimmt.
        # 2) Nur die betroffenen Adressen gezielt neu abfragen. Die neue
        #    Change-Adresse ist bereits in _known_addresses registriert –
        #    ein voller GAP_LIMIT-Scan (discover_addresses, viele
        #    Netzwerk-Roundtrips) ist hier unnötig und bleibt expliziten
        #    Aufrufen bzw. connect() vorbehalten.
        # ──────────────────────────────────────────
        self._invalidate_caches_for(affected)
        self._refresh_addresses(affected)

        return result

    # ========================================================
    # Transaktionshistorie
    # ========================================================

    def get_history(self) -> list[dict]:
        """Gibt die Transaktionshistorie aller Adressen zurück."""
        self._ensure_connected()
        all_txs: dict[str, dict] = {}
        errors = 0

        for address in self._active_addresses():
            try:
                history = self.electrum.get_history(address)
            except (ConnectionError, RuntimeError) as e:
                logger.warning("History-Abfrage für %s fehlgeschlagen: %s", address, e)
                errors += 1
                if not self.electrum or not self.electrum.is_connected:
                    # Verbindung weg: Rest ueberspringen, Ergebnis ist
                    # ohnehin unvollstaendig (siehe last_history_complete).
                    errors += max(0, len(self._known_addresses) - len(all_txs) - 1)
                    break
                continue

            if history:
                self._known_addresses[address]["used"] = True
            for entry in history:
                tx_hash = entry["tx_hash"]
                if tx_hash not in all_txs:
                    all_txs[tx_hash] = {
                        "tx_hash": tx_hash,
                        "height": entry.get("height", 0),
                        "addresses": [address],
                    }
                else:
                    all_txs[tx_hash]["addresses"].append(address)

        # v0.9.8: Aufrufer (GUI, Export) koennen erkennen, ob Adressen
        # wegen Netzwerkfehlern fehlen, statt eine Teilliste als komplett
        # anzuzeigen.
        self.last_history_complete = (errors == 0)
        self.last_history_errors = errors
        return sorted(all_txs.values(), key=lambda t: t["height"], reverse=True)

    # ========================================================
    # Gap-Limit Adress-Scan (Alt-API, an discover_addresses delegiert)
    # ========================================================

    def scan_addresses(self, gap_limit: int = 50) -> int:
        """
        Scannt Adressen bis zum Gap-Limit und gibt die Anzahl der gefundenen
        Adressen mit Transaktionen zurück (Receive + Change kombiniert).

        Delegiert intern an discover_addresses().
        """
        diag = self.discover_addresses(gap_limit=gap_limit)
        return diag["receive"]["with_history"] + diag["change"]["with_history"]

    # ========================================================
    # Info & Darstellung
    # ========================================================

    def info(self) -> dict:
        """Gibt Wallet-Informationen zurück."""
        return {
            "network": self.network["name"],
            "coin": self.network["coin_name"],
            "initialized": self.seed_manager.is_initialized,
            "connected": self.electrum.is_connected if self.electrum else False,
            "receive_addresses": len(self.get_receive_addresses()),
            "change_addresses": len(self.get_change_addresses()),
            "total_addresses": len(self._known_addresses),
            "receive_index": self._receive_index,
            "change_index": self._change_index,
            "gap_limit": self.GAP_LIMIT,
            "last_discover": self._last_discover_iso,
            "next_receive_index": self._receive_index,
            "next_change_index": self._change_index,
            "max_used_receive": self._max_used.get(0),
            "max_used_change": self._max_used.get(1),
            "watched_addresses": len(self._watch),
        }

    def __repr__(self):
        status = "✅" if (self.electrum and self.electrum.is_connected) else "❌"
        return f"DoiWallet({self.network['coin_name']}, connected={status})"
