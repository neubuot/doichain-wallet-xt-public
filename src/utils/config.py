"""
Konfiguration laden, speichern und validieren.

Das XT-API-Secret liegt unter Windows mit DPAPI verschluesselt in der Datei
("dpapi:<base64>"). Lesen kann es nur derselbe Windows-Benutzer auf diesem PC.
"""

import base64
import logging
import os
import yaml
from pathlib import Path

logger = logging.getLogger(__name__)

DPAPI = "dpapi:"


class KonfigFehler(Exception):
    """Die Konfigurationsdatei ist vorhanden, aber nicht lesbar oder nicht schreibbar."""


def _dpapi(daten: bytes, funktion: str) -> bytes:
    """Ruft CryptProtectData oder CryptUnprotectData auf. OSError, wenn es nicht geht."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("laenge", wintypes.DWORD), ("zeiger", ctypes.c_void_p)]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    aufruf = getattr(crypt32, funktion)
    aufruf.argtypes = [ctypes.POINTER(Blob)] + [ctypes.c_void_p] * 4 + [
        wintypes.DWORD, ctypes.POINTER(Blob)]
    aufruf.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    puffer = ctypes.create_string_buffer(daten, len(daten))
    ein, aus = Blob(len(daten), ctypes.addressof(puffer)), Blob()
    # 1 = CRYPTPROTECT_UI_FORBIDDEN: nie ein Fenster zeigen
    if not aufruf(ctypes.byref(ein), None, None, None, None, 1, ctypes.byref(aus)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(aus.zeiger, aus.laenge)
    finally:
        kernel32.LocalFree(aus.zeiger)


def _verschluesselt(wert) -> bool:
    return isinstance(wert, str) and wert.startswith(DPAPI)


def _entschluesseln(wert: str):
    """Klartext zu "dpapi:<base64>" oder None (anderer PC, anderer Benutzer, beschaedigt)."""
    if os.name != "nt":
        return None
    try:
        return _dpapi(base64.b64decode(wert[len(DPAPI):], validate=True),
                      "CryptUnprotectData").decode("utf-8")
    except (OSError, ValueError):
        return None


def _roh_lesen(pfad: Path) -> dict:
    """Inhalt der Datei, das Secret noch wie gespeichert. Fehlende Datei: {}."""
    try:
        daten = pfad.read_bytes()
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise KonfigFehler(f"{pfad} ist nicht lesbar: {e.strerror or e}") from None
    try:
        try:
            inhalt = daten.decode("utf-8-sig")
        except UnicodeDecodeError:
            # Bis 0.9.14 galt die Windows-Kodierung, solche Dateien gibt es noch
            inhalt = daten.decode("cp1252")
        config = yaml.safe_load(inhalt)
    except (ValueError, yaml.YAMLError, RecursionError) as e:
        # Ohne den Originaltext: Er zitiert die Zeile, darin kann ein Schluessel stehen
        stelle = getattr(e, "problem_mark", None)
        raise KonfigFehler(f"{pfad} ist nicht lesbar, Fehler"
                           + (f" bei Zeile {stelle.line + 1}" if stelle else " im Aufbau")) from None
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise KonfigFehler(f"{pfad} ist nicht lesbar, es fehlen die Abschnitte (zum Beispiel xt_com:)")
    config = {name: {} if wert is None else wert for name, wert in config.items()}
    for name in ("general", "safety", "tron", "xt_com"):
        if not isinstance(config.get(name, {}), dict):
            raise KonfigFehler(f"{pfad} ist nicht lesbar, Fehler im Abschnitt {name}")
    return config


def lese_datei(pfad) -> dict:
    """
    Liest eine config.yaml, das XT-Secret im Klartext.

    Laesst es sich nicht entschluesseln (anderer PC), ist es "" und
    config["_hinweise"] nennt den Grund.

    Raises:
        KonfigFehler: Datei vorhanden, aber unlesbar
    """
    config = _roh_lesen(Path(pfad))
    xt = config.get("xt_com", {})
    if _verschluesselt(xt.get("api_secret")):
        klartext = _entschluesseln(xt["api_secret"])
        xt["api_secret"] = klartext or ""
        if klartext is None:
            config["_hinweise"] = [
                "Das XT.com API-Secret lässt sich auf diesem PC oder mit diesem "
                "Windows-Benutzer nicht entschlüsseln. Bitte neu eintragen."]
    return config


def schreibe_datei(pfad, cfg: dict):
    """
    Schreibt die Abschnitte aus cfg, alle anderen in der Datei bleiben erhalten.

    Ein gespeichertes Secret, das sich hier nicht entschluesseln laesst, bleibt
    stehen, bis ein neues kommt (None loescht es). schreibe_datei(pfad, {})
    verschluesselt ein Secret, das noch im Klartext dort steht.

    Raises:
        KonfigFehler: vorhandene Datei unlesbar (sie bleibt unveraendert) oder
                      Schreiben gescheitert
    """
    pfad = Path(pfad)
    alt = _roh_lesen(pfad)
    neu = {**alt, **{k: v for k, v in cfg.items() if not str(k).startswith("_")}}

    xt = dict(neu.get("xt_com") or {})
    gespeichert = alt.get("xt_com", {}).get("api_secret")
    if xt.get("api_secret", "") == "" and _verschluesselt(gespeichert) \
            and _entschluesseln(gespeichert) is None:
        xt["api_secret"] = gespeichert
    secret = xt.get("api_secret")
    tmp = pfad.with_name(pfad.name + ".tmp")
    try:
        if secret and os.name == "nt" and not _verschluesselt(secret):
            xt["api_secret"] = DPAPI + base64.b64encode(
                _dpapi(str(secret).encode("utf-8"), "CryptProtectData")).decode()
        if xt:
            neu["xt_com"] = xt
        inhalt = yaml.safe_dump(neu, default_flow_style=False)

        pfad.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(inhalt)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(pfad)
    except (OSError, yaml.YAMLError) as e:
        try:
            tmp.unlink()
        except OSError:
            pass
        grund = getattr(e, "strerror", None) or type(e).__name__
        raise KonfigFehler(f"{pfad} konnte nicht geschrieben werden: {grund}") from None


def geheimnis_lesbar(pfad) -> bool:
    """Steht das XT-Secret noch im Klartext in der Datei?"""
    try:
        secret = _roh_lesen(Path(pfad)).get("xt_com", {}).get("api_secret")
    except KonfigFehler:
        return False
    return bool(secret) and secret != "DEIN_XT_API_SECRET" and not _verschluesselt(secret)


def load_config(config_path: str = None) -> dict:
    """
    Lädt die Konfiguration aus config.yaml.

    Umgebungsvariablen haben Vorrang vor den Werten in der Datei:
        XT_API_KEY        → xt_com.api_key
        XT_API_SECRET     → xt_com.api_secret
        TRONGRID_API_KEY  → tron.api_key

    Args:
        config_path: Pfad zur Konfigurationsdatei.
                     Standard: config/config.yaml im Projektroot.

    Returns:
        dict mit Konfigurationswerten

    Raises:
        FileNotFoundError: keine config.yaml vorhanden
        KonfigFehler: config.yaml vorhanden, aber unlesbar
    """
    if config_path is None:
        # Projektroot ermitteln (2 Ebenen über src/utils/)
        project_root = Path(__file__).parent.parent.parent
        config_path = project_root / "config" / "config.yaml"

    config_path = Path(config_path)

    if not config_path.exists():
        example_path = config_path.parent / "config.example.yaml"
        raise FileNotFoundError(
            f"Konfigurationsdatei nicht gefunden: {config_path}\n"
            f"Bitte kopiere {example_path} → {config_path} und fülle deine Werte ein."
        )

    _warn_if_world_readable(config_path)

    return _apply_env_overrides(lese_datei(config_path))


def _warn_if_world_readable(config_path: Path):
    """
    Warnt (POSIX), wenn die Konfigurationsdatei für Gruppe oder andere
    Benutzer lesbar ist – sie enthält API-Secrets im Klartext.
    """
    if os.name != "posix":
        return
    try:
        mode = config_path.stat().st_mode
    except OSError:
        return
    if mode & 0o077:
        logger.warning(
            f"⚠️  Die Konfigurationsdatei {config_path} ist für Gruppe/andere Benutzer "
            f"lesbar, enthält aber API-Secrets im Klartext! "
            f"Empfehlung: chmod 600 {config_path}"
        )


def _apply_env_overrides(config: dict) -> dict:
    """
    Überschreibt Secrets aus der YAML-Datei mit Umgebungsvariablen,
    sofern diese gesetzt sind (Env-Variablen haben Vorrang).
    """
    overrides = [
        ("XT_API_KEY", "xt_com", "api_key"),
        ("XT_API_SECRET", "xt_com", "api_secret"),
        ("TRONGRID_API_KEY", "tron", "api_key"),
    ]
    for env_var, section, key in overrides:
        value = os.environ.get(env_var)
        if value:
            section_cfg = config.get(section)
            if not isinstance(section_cfg, dict):
                section_cfg = {}
                config[section] = section_cfg
            section_cfg[key] = value
    return config


def validate_xt_config(config: dict) -> bool:
    """Prüft ob XT.com API-Konfiguration vorhanden ist."""
    xt = config.get("xt_com") or {}
    if not xt.get("api_key") or xt["api_key"] == "DEIN_XT_API_KEY":
        print("⚠️  XT.com API-Key nicht konfiguriert.")
        return False
    if not xt.get("api_secret") or xt["api_secret"] == "DEIN_XT_API_SECRET":
        print("⚠️  XT.com API-Secret nicht konfiguriert.")
        return False
    return True


def validate_tron_config(config: dict) -> bool:
    """
    Prüft ob die Tron-Konfiguration vorhanden ist.

    Geprüft wird nur, was tatsächlich verwendet wird: der TronGrid
    API-Key (tron.api_key). Node-URL und USDT-Contract sind fest im
    TronClient hinterlegt und werden nicht aus der Config gelesen.
    """
    tron = config.get("tron") or {}
    if not tron.get("api_key"):
        print("⚠️  TronGrid API-Key nicht konfiguriert (tron.api_key) – "
              "niedrigere Rate-Limits möglich.")
        return False
    return True
