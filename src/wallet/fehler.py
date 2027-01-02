"""Gemeinsame Fehlerarten des Versands."""


class VersandUnklar(ConnectionError):
    """
    Die Sendung wurde übertragen, aber nicht bestätigt: Sie kann angekommen sein.
    Wer sie ohne Prüfung wiederholt, zahlt womöglich doppelt.
    """

    def __init__(self, txid: str, symbol: str = "", grund: str = ""):
        self.txid, self.symbol, self.grund = txid, symbol, grund
        super().__init__(
            f"Keine Bestätigung vom Netz. Die Sendung {txid} kann trotzdem angekommen sein. "
            "Bitte erst die Transaktionsliste prüfen, nicht erneut senden.")
