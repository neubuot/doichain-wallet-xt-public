# Regressionstests fuer v0.9.11: Bestaetigungen beim Senden und an der Boerse,
# Tageslimit ohne Kurs. Offline und ohne Fenster.
# Ausfuehren:  python -m unittest tests.test_v0911 -v

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wallet_gui
from wallet_gui import WalletApp


def _field(value):
    return SimpleNamespace(get=lambda: value)


class TestAddress(unittest.TestCase):
    def test_group_addr_is_complete(self):
        addr = "NBeispielAdresseNurFuerDenTest1234"
        self.assertEqual(wallet_gui.group_addr(addr).replace(" ", ""), addr)


class TestOrder(unittest.TestCase):
    def _place(self, side="BUY", typ="LIMIT", quantity="100", price="0.02",
               password="richtig", wallet=True):
        """Gibt aus, was an die Boerse ging, was der Dialog zeigte und den Status."""
        app = SimpleNamespace(
            xt=mock.Mock(has_credentials=True), wm=None, status="",
            _order_side=_field(side), _order_type=_field(typ),
            _order_quantity=_field(quantity), _order_price=_field(price),
            update_idletasks=lambda: None, after=lambda ms, cb: cb())
        if wallet:
            app.wm = SimpleNamespace(verify_password=lambda pw: pw == "richtig")
        app._order_status = SimpleNamespace(
            configure=lambda text, text_color: setattr(app, "status", text))
        app.xt.place_limit_order.return_value = {"order_id": "7"}
        app.xt.place_market_order.return_value = {"order_id": "8"}
        thread = lambda target, daemon: SimpleNamespace(start=target)
        with mock.patch.object(wallet_gui, "PasswordConfirmDialog") as dialog, \
                mock.patch.object(wallet_gui.threading, "Thread", side_effect=thread):
            dialog.return_value.get_input.return_value = password
            WalletApp._place_order(app)
        sent = app.xt.place_limit_order.call_args_list + app.xt.place_market_order.call_args_list
        return sent, dialog, app.status

    def test_confirmed_limit_order(self):
        sent, dialog, status = self._place()
        self.assertEqual(sent, [mock.call("buy", 0.02, 100.0)])
        shown = dialog.call_args.kwargs
        self.assertIn("100 DOI KAUFEN", shown["detail"])
        self.assertIn("0.02 USDT", shown["message"])
        self.assertIn("2.0000 USDT", shown["message"])
        self.assertIn("#7", status)

    def test_confirmed_market_sell(self):
        sent, dialog, _ = self._place(side="SELL", typ="MARKET", price="")
        self.assertEqual(sent, [mock.call("sell", 100.0)])
        self.assertIn("100 DOI VERKAUFEN", dialog.call_args.kwargs["detail"])

    def test_nothing_is_sent_without_valid_confirmation(self):
        for kw in ({"password": None}, {"password": ""}, {"password": "falsch"},
                   {"wallet": False}):
            with self.subTest(kw):
                self.assertEqual(self._place(**kw)[0], [])

    def test_invalid_input_is_rejected_before_the_dialog(self):
        for kw in ({"quantity": "-5"}, {"quantity": "0"}, {"quantity": "nan"},
                   {"quantity": "x"}, {"price": "-1"}, {"price": "inf"}, {"price": ""},
                   {"typ": "MARKET"}):
            with self.subTest(kw):
                sent, dialog, status = self._place(**kw)
                self.assertEqual(sent, [])
                dialog.assert_not_called()
                self.assertTrue(status.startswith("❌"))


class TestDailyLimit(unittest.TestCase):
    def _check(self, chain, amount, price, limit=100, answer=False):
        """Gibt (Ergebnis, angezeigte Texte) zurueck. Keine Texte = kein Dialog."""
        app = SimpleNamespace(_price_doi=price, _daily_limit_eur=limit,
                              _get_today_sent_eur=lambda: 10.0)
        app._estimate_eur_value = lambda a, c: WalletApp._estimate_eur_value(app, a, c)
        app.wait_window = lambda dialog: setattr(dialog, "_result", answer)
        with mock.patch.object(wallet_gui, "ctk") as ctk:
            result = WalletApp._check_daily_limit(app, amount, chain)
        return result, " ".join(c.kwargs["text"] for c in ctk.CTkLabel.call_args_list)

    def test_missing_price_warns(self):
        for chain in ("DOI", "wDOI"):
            with self.subTest(chain):
                result, text = self._check(chain, 1_000_000, 0.0)
                self.assertFalse(result)
                self.assertIn("nicht prüfbar", text)
                self.assertTrue(self._check(chain, 5, 0.0, answer=True)[0])

    def test_known_price(self):
        self.assertEqual(self._check("DOI", 100, 0.02), (True, ""))
        result, text = self._check("DOI", 10_000, 0.02)
        self.assertFalse(result)
        self.assertIn("ueberschritten", text)

    def test_no_dialog_when_not_needed(self):
        self.assertEqual(self._check("DOI", 1_000_000, 0.0, limit=0), (True, ""))
        self.assertEqual(self._check("USDT", 5, 0.0), (True, ""))


if __name__ == "__main__":
    unittest.main()
