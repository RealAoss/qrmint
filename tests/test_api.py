import base64
import io
import json
import os
import re
import socket
import struct
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import segno  # noqa: E402
from segno import encoder  # noqa: E402

from qrmint import api  # noqa: E402
from qrmint.app import make_server  # noqa: E402

SVG = "{http://www.w3.org/2000/svg}"


def segment_bytes(text: str) -> tuple[int, bytes]:
    """The mode and the raw data bytes segno puts into the code for ``text``
    (the same call segno.make_qr makes with encoding="utf-8")."""
    seg = encoder.make_segment(text, None, "utf-8")
    bits = seg.bits
    data = bytes(int("".join(str(b) for b in bits[i:i + 8]), 2) for i in range(0, len(bits), 8))
    return seg.mode, data


class TextTests(unittest.TestCase):
    def test_text(self):
        self.assertEqual(api.payload("text", {"text": "https://example.com"})["payload"], "https://example.com")

    def test_empty_is_a_user_error(self):
        for value in ("", "   ", None):
            with self.assertRaises(api.UserError):
                api.payload("text", {"text": value})

    def test_www_warning(self):
        self.assertTrue(api.payload("text", {"text": "www.example.com"})["warnings"])

    def test_unknown_kind_and_bad_fields(self):
        with self.assertRaises(api.UserError):
            api.payload("bitcoin", {})
        with self.assertRaises(api.UserError):
            api.payload("text", "not a dict")


class WifiTests(unittest.TestCase):
    def test_basic(self):
        p = api.payload("wifi", {"ssid": "Home", "password": "secret123", "security": "WPA"})["payload"]
        self.assertEqual(p, "WIFI:T:WPA;S:Home;P:secret123;;")

    def test_escaping(self):
        p = api.payload("wifi", {"ssid": 'My;Net,"x":\\', "password": "a;b,c:d\"e\\f", "security": "WPA", "hidden": True})
        self.assertEqual(p["payload"], 'WIFI:T:WPA;S:My\\;Net\\,\\"x\\"\\:\\\\;P:a\\;b\\,c\\:d\\"e\\\\f;H:true;;')
        self.assertEqual(api.escape_wifi('\\;,:"'), '\\\\\\;\\,\\:\\"')

    def test_open_network_drops_password(self):
        p = api.payload("wifi", {"ssid": "Cafe", "password": "ignored", "security": "nopass"})["payload"]
        self.assertEqual(p, "WIFI:T:nopass;S:Cafe;;")

    def test_arabic_ssid(self):
        p = api.payload("wifi", {"ssid": "بيت", "password": "12345678", "security": "WPA"})["payload"]
        self.assertIn("S:بيت;", p)

    def test_errors(self):
        bad = [
            {"ssid": "", "password": "12345678"},
            {"ssid": "Home", "password": "", "security": "WPA"},
            {"ssid": "Home", "password": "short", "security": "WPA"},
            {"ssid": "x" * 33, "password": "12345678"},
            {"ssid": "ش" * 17, "password": "12345678"},  # 34 bytes in UTF-8
            {"ssid": "Home", "password": "12345678", "security": "WPA9"},
        ]
        for f in bad:
            with self.assertRaises(api.UserError, msg=f):
                api.payload("wifi", f)

    def test_wep_warns(self):
        r = api.payload("wifi", {"ssid": "Old", "password": "abcde", "security": "WEP"})
        self.assertTrue(r["payload"].startswith("WIFI:T:WEP;"))
        self.assertTrue(any("WEP" in w for w in r["warnings"]))


class VcardTests(unittest.TestCase):
    def test_full_card(self):
        p = api.payload("vcard", {
            "given": "Ann", "family": "Lee", "org": "Acme, Inc.", "title": "CEO; founder",
            "phones": "+1 202 555 0100\n\n+1 (202) 555-0101", "emails": "ann@example.com",
            "url": "https://example.com", "street": "1 Main St\nFloor 2", "city": "Springfield",
            "region": "", "postcode": "12345", "country": "USA"})["payload"]
        lines = p.split("\r\n")
        self.assertEqual(lines[:4], ["BEGIN:VCARD", "VERSION:3.0", "N:Lee;Ann;;;", "FN:Ann Lee"])
        self.assertIn("ORG:Acme\\, Inc.", lines)
        self.assertIn("TITLE:CEO\\; founder", lines)
        self.assertIn("TEL:+1 202 555 0100", lines)
        self.assertIn("TEL:+1 (202) 555-0101", lines)
        self.assertIn("EMAIL;TYPE=INTERNET:ann@example.com", lines)
        self.assertIn("URL:https://example.com", lines)
        self.assertIn("ADR:;;1 Main St\\nFloor 2;Springfield;;12345;USA", lines)
        self.assertEqual(lines[-1], "END:VCARD")

    def test_escape(self):
        self.assertEqual(api.escape_vcard("a\\b;c,d\ne"), "a\\\\b\\;c\\,d\\ne")

    def test_arabic_name_is_utf8_in_the_code(self):
        p = api.payload("vcard", {"given": "محمد", "family": "الخطيب", "phones": "+965 2000 0000"})["payload"]
        self.assertIn("N:الخطيب;محمد;;;", p)
        self.assertIn("FN:محمد الخطيب", p)
        # What segno writes into the code is the UTF-8 bytes of the card, in byte mode,
        # which is what phone readers expect for non-Latin text.
        mode, data = segment_bytes(p)
        self.assertEqual(mode, 4)  # byte mode
        self.assertEqual(data, p.encode("utf-8"))
        r = api.render("vcard", {"given": "محمد", "family": "الخطيب"}, {})
        self.assertEqual(r["mode"], "byte")
        self.assertEqual(r["bytes"], len(r["payload"].encode("utf-8")))
        self.assertGreater(r["bytes"], r["chars"])

    def test_errors(self):
        for f in ({}, {"given": " "}, {"given": "A", "phones": "call me"}, {"given": "A", "emails": "nope"},
                  {"given": "A", "url": "http://a b"}):
            with self.assertRaises(api.UserError, msg=f):
                api.payload("vcard", f)


class OtherKindsTests(unittest.TestCase):
    def test_email(self):
        p = api.payload("email", {"to": "a@example.com", "subject": "Hi & bye", "body": "line 1\nسطر"})["payload"]
        self.assertEqual(p, "mailto:a@example.com?subject=Hi%20%26%20bye&body=line%201%0D%0A%D8%B3%D8%B7%D8%B1")
        self.assertEqual(api.payload("email", {"to": "a@example.com"})["payload"], "mailto:a@example.com")
        with self.assertRaises(api.UserError):
            api.payload("email", {"to": "not an email"})

    def test_sms_and_tel(self):
        self.assertEqual(api.payload("sms", {"number": "+965 2000 0000", "message": "hi: there"})["payload"],
                         "SMSTO:+965 2000 0000:hi: there")
        r = api.payload("tel", {"number": "+965 (2000) 0000"})
        self.assertEqual(r["payload"], "tel:+96520000000")
        self.assertEqual(r["warnings"], [])
        self.assertTrue(api.payload("tel", {"number": "2000 0000"})["warnings"])
        for k in ("sms", "tel"):
            with self.assertRaises(api.UserError):
                api.payload(k, {"number": ""})
            with self.assertRaises(api.UserError):
                api.payload(k, {"number": "abc"})

    def test_geo(self):
        self.assertEqual(api.payload("geo", {"lat": "29.3759", "lon": "47.9774"})["payload"], "geo:29.3759,47.9774")
        self.assertEqual(api.payload("geo", {"lat": "-33,8688", "lon": "151.2093000"})["payload"], "geo:-33.8688,151.2093")
        for f in ({"lat": "91", "lon": "0"}, {"lat": "0", "lon": "-181"}, {"lat": "x", "lon": "0"},
                  {"lat": "", "lon": "1"}, {"lat": "nan", "lon": "1"}):
            with self.assertRaises(api.UserError, msg=f):
                api.payload("geo", f)


SAMPLES = {
    "text": {"text": "https://example.com/a?b=c"},
    "wifi": {"ssid": "Home;1", "password": "pass:word,1", "security": "WPA"},
    "vcard": {"given": "محمد", "family": "الخطيب", "phones": "+965 2000 0000", "emails": "m@example.com"},
    "email": {"to": "a@example.com", "subject": "Hello"},
    "sms": {"number": "+96520000000", "message": "مرحبا"},
    "tel": {"number": "+96520000000"},
    "geo": {"lat": "29.3759", "lon": "47.9774"},
}


class EncodeTests(unittest.TestCase):
    def test_every_kind_encodes_at_every_level(self):
        for kind, fields in SAMPLES.items():
            last = 0
            for level in "LMQH":
                r = api.render(kind, fields, {"error": level})
                self.assertEqual(r["error"], level, (kind, level))  # chosen level, not boosted
                self.assertGreaterEqual(r["version"], last)
                last = r["version"]
                self.assertTrue(r["svg"].startswith("<svg"))
                _, data = segment_bytes(r["payload"])
                if r["mode"] == "byte":
                    self.assertEqual(data, r["payload"].encode("utf-8"))

    def test_level_is_applied_and_not_boosted(self):
        # segno would raise M to Q or H for free; the app keeps the level the user chose.
        self.assertNotEqual(segno.make_qr("hi", error="M").error, "M")
        self.assertEqual(api.make("text", {"text": "hi"}, {"error": "M"})[2].error, "M")
        self.assertFalse(api.make("text", {"text": "hi"}, {})[2].is_micro)

    def test_bad_options(self):
        for o in ({"error": "X"}, {"border": -1}, {"border": "a"}, {"dark": "red"}, {"light": "#12"}):
            with self.assertRaises(api.UserError, msg=o):
                api.render("text", {"text": "x"}, o)

    def test_too_long(self):
        with self.assertRaises(api.UserError) as cm:
            api.render("text", {"text": "x" * 3000}, {"error": "H"})
        self.assertIn("too long", str(cm.exception))

    def test_dense_and_quiet_zone_warnings(self):
        r = api.render("text", {"text": "y" * 1200}, {"error": "M"})
        self.assertGreaterEqual(r["version"], 25)
        self.assertTrue(any("dense" in w for w in r["warnings"]))
        r = api.render("text", {"text": "x"}, {"border": 1})
        self.assertTrue(any("quiet zone" in w for w in r["warnings"]))


class ContrastTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(api.contrast("#000", "#fff")["level"], "ok")
        self.assertEqual(api.contrast("#000000", "#ffffff")["ratio"], 21.0)
        self.assertEqual(api.contrast("#1e3a8a", "#ffffff")["level"], "ok")
        low = api.contrast("#999999", "#ffffff")
        self.assertEqual(low["level"], "bad")
        mid = api.contrast("#666666", "#ffffff")
        self.assertEqual(mid["level"], "warn")
        inv = api.contrast("#ffffff", "#000000")
        self.assertTrue(inv["inverted"])
        self.assertEqual(inv["level"], "warn")
        self.assertIn("light-on-dark", inv["message"])

    def test_render_reports_it(self):
        r = api.render("text", {"text": "x"}, {"dark": "#ffff00", "light": "#ffffff"})
        self.assertEqual(r["contrast"]["level"], "bad")
        self.assertIn(r["contrast"]["message"], r["warnings"])

    def test_bad_colour(self):
        with self.assertRaises(api.UserError):
            api.contrast("black", "#fff")


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "مجلد مع مسافة")
        os.mkdir(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_png(self):
        f = api.export_png("wifi", SAMPLES["wifi"], {"error": "Q", "border": 4}, 1024)
        self.assertTrue(f["name"].startswith("qr-wifi-Home"))
        self.assertTrue(f["name"].endswith(".png"))
        data = base64.b64decode(f["data"])
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (f["width"], f["width"]))
        self.assertLessEqual(f["width"], 1024)
        self.assertGreater(f["width"], 1024 * 0.8)
        path = os.path.join(self.dir, "رمز واي فاي.png")
        out = api.save_bytes(path, f["data"])
        self.assertEqual(out["bytes"], len(data))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), data)

    def test_png_size_limits(self):
        for px in (10, 99999, "big"):
            with self.assertRaises(api.UserError):
                api.export_png("text", {"text": "x"}, {}, px)

    def test_svg(self):
        f = api.export_svg("vcard", SAMPLES["vcard"], {"dark": "#1e3a8a"}, 50)
        root = ET.fromstring(base64.b64decode(f["data"]))
        self.assertEqual((root.get("width"), root.get("height")), ("50mm", "50mm"))
        modules = api.render("vcard", SAMPLES["vcard"], {})["modules"] + 8
        self.assertEqual(root.get("viewBox"), f"0 0 {modules} {modules}")
        self.assertIn("#1e3a8a", base64.b64decode(f["data"]).decode())
        self.assertTrue(f["name"].startswith("qr-vcard-محمد الخطيب"))

    def test_wifi_card(self):
        fields = {"ssid": "Cafe <&> \"Guest\"", "password": "pa<ss>&word", "security": "WPA"}
        c = api.wifi_card(fields, {})
        root = ET.fromstring(base64.b64decode(c["data"]))
        texts = ["".join(t.itertext()) for t in root.iter(SVG + "text")]
        self.assertIn(fields["ssid"], texts)
        self.assertIn(fields["password"], texts)
        self.assertEqual(root.get("width"), "100mm")
        self.assertTrue(list(root.iter(SVG + "path")))  # the code itself
        self.assertTrue(c["name"].endswith("-card.svg"))
        open_card = api.wifi_card({"ssid": "Open", "security": "nopass"}, {})
        self.assertIn("Open network: no password", open_card["svg"])

    def test_wifi_card_in_arabic(self):
        fields = {"ssid": "Cafe Guest", "password": "coffee-and-cake-7", "security": "WPA"}
        c = api.wifi_card(fields, {}, "ar")
        root = ET.fromstring(base64.b64decode(c["data"]))
        self.assertEqual(root.get("{http://www.w3.org/XML/1998/namespace}lang"), "ar")
        texts = {"".join(t.itertext()): t for t in root.iter(SVG + "text")}
        for label in ("اسم الشبكة", "كلمة المرور", "واي فاي"):
            self.assertEqual(texts[label].get("direction"), "rtl", label)
        # the network name and the password stay left-to-right
        self.assertEqual(texts["Cafe Guest"].get("direction"), "ltr")
        self.assertEqual(texts["coffee-and-cake-7"].get("direction"), "ltr")
        self.assertNotIn("Password", c["svg"])
        en = api.wifi_card(fields, {}, "en")["svg"]
        self.assertIn("Network name", en)
        self.assertNotIn("كلمة", en)
        self.assertEqual(api.wifi_card(fields, {}, "xx")["lang"], "en")
        self.assertIn("شبكة مفتوحة", api.wifi_card({"ssid": "Open", "security": "nopass"}, {}, "ar")["svg"])

    def test_no_overwrite_unless_asked(self):
        path = os.path.join(self.dir, "a.svg")
        api.save_bytes(path, base64.b64encode(b"first").decode())
        with self.assertRaises(api.UserError):
            api.save_bytes(path, base64.b64encode(b"second").decode())
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"first")
        api.save_bytes(path, base64.b64encode(b"second").decode(), overwrite=True)  # picked in a save dialog
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"second")

    def test_bad_targets(self):
        b64 = base64.b64encode(b"x").decode()
        with self.assertRaises(api.UserError):
            api.save_bytes(os.path.join(self.dir, "missing", "a.png"), b64)
        with self.assertRaises(api.UserError):
            api.save_bytes(self.dir, b64, overwrite=True)
        with self.assertRaises(api.UserError):
            api.save_bytes("", b64)
        with self.assertRaises(api.UserError):
            api.save_bytes(os.path.join(self.dir, "b.png"), "!!not base64")


class DispatchTests(unittest.TestCase):
    def test_errors_never_raise(self):
        a = api.Api()
        self.assertEqual(a.dispatch("nope", []), {"error": "unknown call 'nope'", "code": "call_unknown"})
        self.assertIn("error", a.dispatch("render", ["text", {"text": ""}, {}]))
        self.assertIn("error", a.dispatch("render", "not a list"))
        self.assertIn("error", a.dispatch("render", [1, 2, 3, 4, 5, 6]))
        self.assertNotIn("save_bytes", a._table)  # the browser page cannot write files by path
        self.assertEqual(a.dispatch("versions", [])["result"]["segno"], segno.__version__)


class MessageCodeTests(unittest.TestCase):
    def test_errors_carry_a_code_and_params(self):
        out = api.Api().dispatch("payload", ["email", {"to": "nope"}])
        self.assertEqual(out["code"], "email_bad")
        self.assertEqual(out["params"], {"value": "nope"})
        self.assertIn("email address", out["error"])
        out = api.Api().dispatch("render", ["geo", {"lat": "95", "lon": "0"}, {}])
        self.assertEqual((out["code"], out["params"]), ("coord_range", {"what": "latitude", "limit": "90"}))
        out = api.Api().dispatch("render", ["text", {"text": "x" * 3000}, {"error": "H"}])
        self.assertEqual((out["code"], out["params"]["level"], out["params"]["bytes"]), ("too_long", "H", 3000))

    def test_warnings_have_codes_in_the_same_order(self):
        r = api.render("tel", {"number": "2000 0000"}, {"border": 1, "dark": "#666666"})
        self.assertEqual([w["code"] for w in r["warning_codes"]], ["tel_no_country", "contrast_low", "quiet_tiny"])
        self.assertEqual(len(r["warnings"]), len(r["warning_codes"]))
        self.assertEqual(api.contrast("#000", "#fff")["code"], "contrast_ok")

    def test_every_code_has_an_arabic_text_in_the_page(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "src", "qrmint", "api.py"), encoding="utf-8") as fh:
            source = fh.read()
        with open(os.path.join(here, "src", "qrmint", "ui", "index.html"), encoding="utf-8") as fh:
            page = fh.read()
        block = page[page.index("const AR_MSG"):page.index("const AR_WORDS")]
        arabic = set(re.findall(r"^\s*(\w+):", block, re.M)) | set(re.findall(r",\s*(\w+):", block))
        codes = set(re.findall(r'UserError\([^()]*?(?:\([^()]*\)[^()]*?)*,\s*"(\w+)"', source, re.S))
        codes |= set(re.findall(r'_warn\("(\w+)"', source))
        codes |= {"contrast_bad", "contrast_inverted", "contrast_low", "contrast_ok"}
        self.assertGreater(len(codes), 30)
        self.assertEqual(sorted(codes - arabic), [])


class UpdateTests(unittest.TestCase):
    def check_with(self, reply=None, error=None):
        def fake(timeout=10):
            if error is not None:
                raise error
            return reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        with mock.patch.object(api, "_fetch_latest", fake), mock.patch.object(api, "__version__", "0.2.0"):
            return api.check_update()

    def test_versions_compare_as_numbers(self):
        self.assertEqual(api.parse_version("v0.10.0"), (0, 10, 0))
        self.assertGreater(api.parse_version("0.10.0"), api.parse_version("0.9.9"))
        self.assertEqual(api.parse_version("1.2"), (1, 2, 0))
        self.assertEqual(api.parse_version("v1.2.3-beta.1"), (1, 2, 3))
        for bad in ("", "latest", "v", "1..2", None):
            with self.assertRaises(ValueError):
                api.parse_version(bad)

    def test_newer(self):
        url = "https://github.com/RealAoss/qrmint/releases/tag/v0.10.0"
        r = self.check_with({"tag_name": "v0.10.0", "html_url": url})
        self.assertEqual(r, {"current": "0.2.0", "latest": "0.10.0", "newer": True, "url": url})

    def test_same_and_older(self):
        self.assertFalse(self.check_with({"tag_name": "v0.2.0"})["newer"])
        self.assertFalse(self.check_with({"tag_name": "0.1.9"})["newer"])

    def test_foreign_release_url_is_not_passed_on(self):
        r = self.check_with({"tag_name": "v9.0.0", "html_url": "https://evil.example/qrmint"})
        self.assertEqual(r["url"], "https://github.com/RealAoss/qrmint/releases/latest")

    def test_bad_replies(self):
        for reply in (b"not json", b"\xff\xfe", {"name": "no tag"}, {"tag_name": "nightly"}, [1, 2], {"tag_name": None}):
            with self.assertRaises(api.UserError, msg=reply) as cm:
                self.check_with(reply)
            self.assertEqual(cm.exception.code, "update_bad_reply")

    def test_network_failures(self):
        cases = [
            (urllib.error.URLError("no route"), "update_offline"),
            (socket.timeout("timed out"), "update_offline"),
            (TimeoutError(), "update_offline"),
            (ConnectionResetError(), "update_offline"),
            (urllib.error.HTTPError(api.LATEST_API, 403, "rate limited", {}, io.BytesIO()), "update_rate_limited"),
            (urllib.error.HTTPError(api.LATEST_API, 404, "not found", {}, io.BytesIO()), "update_no_release"),
            (urllib.error.HTTPError(api.LATEST_API, 502, "bad gateway", {}, io.BytesIO()), "update_http"),
        ]
        for exc, code in cases:
            with self.assertRaises(api.UserError, msg=code) as cm:
                self.check_with(error=exc)
            self.assertEqual(cm.exception.code, code)
        # through dispatch it never raises
        with mock.patch.object(api, "_fetch_latest", side_effect=urllib.error.URLError("x")):
            self.assertEqual(api.Api().dispatch("check_update", [])["code"], "update_offline")

    def test_request_is_get_with_user_agent_and_timeout(self):
        seen = {}

        class Reply(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout):
            seen.update(url=req.full_url, method=req.get_method(), agent=req.get_header("User-agent"), timeout=timeout)
            return Reply(b'{"tag_name": "v0.2.0"}')
        with mock.patch.object(api.urllib.request, "urlopen", fake_urlopen):
            api.check_update()
        self.assertEqual(seen, {"url": "https://api.github.com/repos/RealAoss/qrmint/releases/latest",
                                "method": "GET", "agent": f"qrmint/{api.__version__}", "timeout": 10})

    def test_open_release_only_for_this_repo(self):
        with mock.patch.object(api.webbrowser, "open") as opened:
            for bad in ("https://evil.example/", "http://github.com/RealAoss/qrmint/releases/latest",
                        "https://github.com/someone/qrmint/releases/latest", "javascript:alert(1)",
                        "https://github.com/RealAoss/qrmint/releases/tag/v1?x=https://evil.example",
                        "https://github.com.evil.example/RealAoss/qrmint/releases", "file:///C:/x", None, 42):
                with self.assertRaises(api.UserError, msg=bad) as cm:
                    api.open_release(bad)
                self.assertEqual(cm.exception.code, "url_refused")
            opened.assert_not_called()
            good = "https://github.com/RealAoss/qrmint/releases/tag/v0.3.0"
            self.assertEqual(api.open_release(good), {"opened": good})
            opened.assert_called_once_with(good)

    def test_nothing_is_fetched_without_a_click(self):
        with mock.patch.object(api.urllib.request, "urlopen", side_effect=AssertionError("network")):
            api.render("text", {"text": "x"}, {})
            api.wifi_card({"ssid": "a", "password": "12345678"}, {}, "ar")
            api.versions()


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, cls.token = make_server(0, "test-token")
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, body, token="test-token", host=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api", data=json.dumps(body).encode(),
                                     headers={"X-Qrmint-Token": token, "Content-Type": "application/json"})
        if host:
            req.add_header("Host", host)
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as exc:
            exc.close()
            return exc.code, None

    def test_page_carries_the_token(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=10) as res:
            self.assertIn(b'content="test-token"', res.read())

    def test_call(self):
        status, out = self.post({"name": "payload", "args": ["tel", {"number": "+1 202 555 0100"}]})
        self.assertEqual(status, 200)
        self.assertEqual(out["result"]["payload"], "tel:+12025550100")

    def test_wrong_token_or_host_is_refused(self):
        self.assertEqual(self.post({"name": "versions", "args": []}, token="guess")[0], 403)
        self.assertEqual(self.post({"name": "versions", "args": []}, host="evil.example:80")[0], 403)


if __name__ == "__main__":
    unittest.main()
