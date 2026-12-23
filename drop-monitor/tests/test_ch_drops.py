"""Chrome Hearts' real December 2026 drops, which the hoodies-and-tops filter threw away."""
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from chmonitor import site, telegram
from chmonitor.monitor import Monitor, load_config
from chmonitor.notify import Notifier
from chmonitor.site import FetchError
from tests.test_ch_hidden import FakeCH, tile, variation


class Recorder(Notifier):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.sent = []

    def send(self, ev):
        self.sent.append(ev)


class ChromeHeartsDropTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        cfg = load_config(None)
        cfg["state_file"] = str(Path(self.tmp.name) / "s.json")
        self.n = Recorder(cfg)
        self.shop = FakeCH(tile("176354XXXXXX349"), {})
        self.mon = Monitor(cfg, client=self.shop, notifier=self.n, store="chromehearts")
        self.mon.run_once()

    def test_hat_and_pendants_alert_candle_does_not(self):
        self.shop.grid += (tile("196451F3FOSZ02E", "TRUCKER HAT", "Hat") + tile("175364XXXXXX445", "CH CROSS", "Silichrome")
                           + tile("999999XXXXXX001", "+44+ Candle", "Scents"))
        self.mon.run_once()
        self.assertEqual({e.product.name for e in self.n.sent}, {"TRUCKER HAT", "CH CROSS"})
        self.assertEqual({e["title"]: e["muted"] for e in self.mon.state.events}["신상품: +44+ Candle"], True)

    def test_listed_first_then_in_stock(self):
        """17 Nov: the hoodie page went up sold out, stock went live nine minutes later."""
        pid = "444444BLUXXX004"
        self.shop.grid += tile(pid, "BLUE GLITTER HOODIE", "hoodie")
        self.shop.variations[pid] = variation(pid, "BLUE GLITTER HOODIE", sizes={"MED": ("M", False)})
        self.mon.run_once()
        self.assertFalse(self.n.sent[0].info.get("priority"))
        self.shop.variations[pid] = variation(pid, "BLUE GLITTER HOODIE", sizes={"MED": ("M", True)})
        self.mon.run_once()
        self.assertEqual([e.kind for e in self.n.sent], ["new_product", "restock"])
        self.assertTrue(self.n.sent[1].info["priority"])

    def test_alert_goes_out_before_the_hidden_link_pass(self):
        order = []
        real = self.mon.hidden.scan
        self.mon.hidden.scan = lambda *a, **k: (order.append("hidden"), real(*a, **k))[1]
        self.n.send = lambda ev: order.append(ev.product.name)
        self.shop.grid += tile("444444BLUXXX004", "BLUE GLITTER HOODIE", "hoodie")
        self.mon.run_once()
        self.assertEqual(order, ["BLUE GLITTER HOODIE", "hidden"])

    def test_product_leaving_the_grid_but_open_by_link_is_quiet(self):
        pid = "444444BLUXXX004"
        self.shop.variations[pid] = variation(pid, "BLUE GLITTER HOODIE", sizes={"MED": ("M", True)})
        self.shop.variations[pid]["product"]["price"]["sales"]["decimalPrice"] = "255.00"  # as on the tile
        grid = self.shop.grid
        self.shop.grid = grid + tile(pid, "BLUE GLITTER HOODIE", "hoodie")
        self.mon.run_once()
        self.shop.grid = grid
        self.mon.run_once()  # off the grid, found by link
        self.mon.run_once()
        self.assertEqual(len(self.n.sent), 1)
        self.shop.variations.clear()
        self.mon.run_once()
        self.assertFalse(self.mon.state.products[pid].listed)

    def test_one_server_error_does_not_cost_the_check(self):
        real, fails = self.shop.get, [1]

        def flaky(url):
            if "cgid=root" in url and fails:
                fails.pop()
                raise FetchError(url, 503, "busy")
            return real(url)
        self.shop.get = flaky
        self.shop.grid += tile("196451F3FOSZ02E", "TRUCKER HAT", "Hat")
        self.mon.run_once()
        self.assertEqual(len(self.n.sent), 1)

    def test_forbidden_is_not_retried(self):
        calls = []

        class C:
            def get(self, url):
                calls.append(url)
                raise FetchError(url, 403, "no")
        with self.assertRaises(FetchError):
            site.get_retry(C(), "u")
        self.assertEqual(len(calls), 1)


class TelegramRetryTests(unittest.TestCase):
    def err(self, code):
        return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"<html>"))

    def test_bad_gateway_is_retried(self):
        ok = mock.MagicMock()
        ok.__enter__.return_value.read.return_value = json.dumps({"ok": True, "result": {"id": 1}}).encode()
        with mock.patch("urllib.request.urlopen", side_effect=[self.err(502), self.err(502), ok]):
            self.assertEqual(telegram.call("t", "sendMessage"), {"id": 1})

    def test_bad_token_is_not(self):
        with mock.patch("urllib.request.urlopen", side_effect=[self.err(401)]) as m:
            with self.assertRaises(telegram.TelegramError):
                telegram.call("t", "sendMessage")
            self.assertEqual(m.call_count, 1)
