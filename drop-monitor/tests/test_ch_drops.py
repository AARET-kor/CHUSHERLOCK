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
from tests.ch_fakes import FakeCH, tile, variation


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

    def test_slipping_out_of_one_read_is_quiet_but_leaving_is_noticed(self):
        pid, grid = "444444BLUXXX004", self.shop.grid
        self.shop.grid = full = grid + tile(pid, "BLUE GLITTER HOODIE", "hoodie")
        self.mon.run_once()
        self.shop.grid = grid
        self.mon.run_once()
        self.mon.run_once()
        self.shop.grid = full
        self.mon.run_once()
        self.assertEqual([e.kind for e in self.n.sent], ["new_product"])
        self.shop.grid = grid
        for _ in range(3):
            self.mon.run_once()
        self.assertFalse(self.mon.state.products[pid].listed)
        self.shop.grid = full
        self.mon.run_once()
        self.assertEqual([e.kind for e in self.n.sent], ["new_product", "relisted"])

    def test_no_hidden_links_and_old_ones_leave_quietly(self):
        self.assertIsNone(self.mon.hidden)
        old = self.mon.state.products["176354XXXXXX349"]
        self.mon.state.products["175364XXXXXX445"] = site.Product.from_dict(
            {**old.to_dict(), "pid": "175364XXXXXX445", "name": "CH CROSS", "category": "Silichrome", "hidden": True})
        for _ in range(3):
            self.mon.run_once()
        self.assertFalse(self.mon.state.products["175364XXXXXX445"].listed)
        self.assertEqual(self.n.sent, [])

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

    def test_long_outage_delivers_late(self):
        import time

        from chmonitor import notify
        from chmonitor.monitor import sample_event
        cfg = load_config(None)
        cfg["telegram"].update(enabled=True, bot_token="t", chat_id="1")
        cfg.update(desktop=False, sound=False, auto_open_browser=False)
        n, tries = Notifier(cfg), []

        def send(m, link):
            tries.append(m.title)
            if len(tries) < 3:
                raise telegram.TemporaryTelegramError("sendMessage: 502 Bad Gateway")
        n._telegram = send
        with mock.patch.object(notify, "LATER_WAITS", (0.01, 0.01, 0.01)):
            n.send(sample_event("chromehearts"))
            time.sleep(0.3)
        self.assertEqual(len(tries), 3)
        self.assertTrue(n.health["telegram"]["ok"])
