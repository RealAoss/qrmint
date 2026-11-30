"""The functions behind the window.

Every function takes plain JSON values and returns a JSON-ready dict, so the
same code serves the desktop window (pywebview) and the browser fallback
(a local HTTP server). The QR codes are drawn by segno on this computer. The
only network request is ``check_update``, made only when the user clicks
"Check for updates".

Messages for the user carry a stable ``code`` and its ``params`` next to the
English text, so the page can show them in Arabic too.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import re
import socket
import urllib.error
import urllib.request
import webbrowser
from urllib.parse import quote

import segno
from segno import encoder as _encoder

from . import __version__

KINDS = ("text", "wifi", "vcard", "email", "sms", "tel", "geo")
ERROR_LEVELS = {
    "L": "about 7% of the code can be damaged or covered and it still scans",
    "M": "about 15% of the code can be damaged or covered and it still scans",
    "Q": "about 25% of the code can be damaged or covered and it still scans",
    "H": "about 30% of the code can be damaged or covered and it still scans",
}
WIFI_SECURITY = {"WPA": "WPA", "WEP": "WEP", "nopass": "nopass"}
LANGS = ("en", "ar")
MAX_FIELD = 4000
PNG_SIZES = (128, 4096)
SVG_MM = (10, 500)
_COLOUR = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
_EMAIL = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
_PHONE = re.compile(r"^\+?[0-9 ()./-]{3,30}$")

REPO = "RealAoss/qrmint"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
_RELEASE_PAGE = re.compile(r"^https://github\.com/RealAoss/qrmint/releases(/(latest|tag/[A-Za-z0-9._-]+))?/?$")


class UserError(ValueError):
    """A message meant for the person using the app.

    ``code`` is stable (the page translates it); ``params`` fill the
    placeholders of the translated text.
    """

    def __init__(self, message: str, code: str = "error", **params) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


def _warn(code: str, text: str, **params) -> dict:
    return {"code": code, "text": text, "params": params}


def _split(warns: list[dict]) -> tuple[list[str], list[dict]]:
    return [w["text"] for w in warns], [{"code": w["code"], "params": w["params"]} for w in warns]


# -- small helpers -----------------------------------------------------------

def _field(fields: dict, key: str, limit: int = MAX_FIELD) -> str:
    value = fields.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        value = str(value)
    if len(value) > limit:
        raise UserError(f"{key} is too long (at most {limit} characters)", "field_too_long", field=key, limit=limit)
    return value


def _lines(text: str) -> list[str]:
    return [t.strip() for t in re.split(r"[\r\n]+", text or "") if t.strip()]


def _phone(value: str, what: str = "phone number") -> str:
    value = value.strip()
    if not _PHONE.match(value) or sum(c.isdigit() for c in value) < 3:
        raise UserError(f"{what} {value!r} does not look like a phone number "
                        "(digits, spaces, + - ( ) only)", "phone_bad", value=value)
    return value


def _email(value: str) -> str:
    value = value.strip()
    if not _EMAIL.match(value):
        raise UserError(f"{value!r} does not look like an email address", "email_bad", value=value)
    return value


def escape_wifi(value: str) -> str:
    """Escape a value for the WIFI: format (backslash, ; , : and ")."""
    return re.sub(r'([\\;,:"])', r"\\\1", value)


def escape_vcard(value: str) -> str:
    """Escape a vCard 3.0 text value (RFC 2426): backslash, ; , and newlines."""
    value = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return re.sub(r"\r\n|\r|\n", r"\\n", value)


# -- payloads ----------------------------------------------------------------

def _text(f: dict) -> tuple[str, list]:
    text = _field(f, "text")
    if not text.strip():
        raise UserError("type some text or a link", "text_empty")
    warnings = []
    t = text.strip().lower()
    if t.startswith("www.") and " " not in t:
        warnings.append(_warn("www", "links that start with www. may be read as plain text: add https:// in front"))
    return text, warnings


def _wifi(f: dict) -> tuple[str, list]:
    ssid = _field(f, "ssid", 200)
    password = _field(f, "password", 200)
    security = _field(f, "security", 20) or "WPA"
    hidden = bool(f.get("hidden"))
    warnings = []
    if not ssid:
        raise UserError("type the network name (SSID)", "ssid_empty")
    if len(ssid.encode("utf-8")) > 32:
        raise UserError("a Wi-Fi network name is at most 32 bytes (fewer letters in Arabic, which take 2 bytes each)",
                        "ssid_too_long")
    if security not in WIFI_SECURITY:
        raise UserError(f"unknown security type: {security!r}", "security_unknown", value=security)
    if security == "nopass":
        password = ""
    elif not password:
        raise UserError("type the password, or choose 'none' for an open network", "wifi_password_missing")
    elif security == "WPA":
        is_hex64 = len(password) == 64 and all(c in "0123456789abcdefABCDEF" for c in password)
        if not (8 <= len(password) <= 63 or is_hex64):
            raise UserError("a WPA/WPA2/WPA3 password has 8 to 63 characters", "wpa_length")
    elif security == "WEP":
        if len(password) not in (5, 13, 10, 26):
            warnings.append(_warn("wep_length", "a WEP key is usually 5 or 13 characters, or 10 or 26 hex digits"))
        warnings.append(_warn("wep_insecure", "WEP is not secure any more; use WPA2 or WPA3 if your router allows it"))
    parts = [f"T:{WIFI_SECURITY[security]}", f"S:{escape_wifi(ssid)}"]
    if password:
        parts.append(f"P:{escape_wifi(password)}")
    if hidden:
        parts.append("H:true")
    return "WIFI:" + ";".join(parts) + ";;", warnings


def _vcard(f: dict) -> tuple[str, list]:
    given = _field(f, "given", 200).strip()
    family = _field(f, "family", 200).strip()
    if not given and not family:
        raise UserError("type a name for the contact", "vcard_name_missing")
    phones = [_phone(p) for p in _lines(_field(f, "phones", 1000))]
    emails = [_email(e) for e in _lines(_field(f, "emails", 1000))]
    org = _field(f, "org", 200).strip()
    title = _field(f, "title", 200).strip()
    url = _field(f, "url", 500).strip()
    if url and re.search(r"\s", url):
        raise UserError("the website cannot contain spaces", "url_spaces")
    adr = [_field(f, k, 300).strip() for k in ("street", "city", "region", "postcode", "country")]
    full = " ".join(p for p in (given, family) if p)
    out = ["BEGIN:VCARD", "VERSION:3.0",
           f"N:{escape_vcard(family)};{escape_vcard(given)};;;",
           f"FN:{escape_vcard(full)}"]
    if org:
        out.append(f"ORG:{escape_vcard(org)}")
    if title:
        out.append(f"TITLE:{escape_vcard(title)}")
    out += [f"TEL:{p}" for p in phones]
    out += [f"EMAIL;TYPE=INTERNET:{e}" for e in emails]
    if url:
        out.append(f"URL:{url}")
    if any(adr):
        out.append("ADR:;;" + ";".join(escape_vcard(a) for a in adr))
    out.append("END:VCARD")
    warnings = []
    if not phones and not emails:
        warnings.append(_warn("vcard_name_only", "no phone number or email: the contact will only have a name"))
    return "\r\n".join(out), warnings


def _mail(f: dict) -> tuple[str, list]:
    to = _email(_field(f, "to", 300))
    subject = _field(f, "subject", 500)
    body = re.sub(r"\r\n|\r|\n", "\r\n", _field(f, "body"))
    query = []
    if subject:
        query.append("subject=" + quote(subject, safe=""))
    if body:
        query.append("body=" + quote(body, safe=""))
    return f"mailto:{to}" + ("?" + "&".join(query) if query else ""), []


def _sms(f: dict) -> tuple[str, list]:
    number = _phone(_field(f, "number", 60))
    message = _field(f, "message", 1000)
    return f"SMSTO:{number}:{message}", []


def _tel(f: dict) -> tuple[str, list]:
    number = _phone(_field(f, "number", 60))
    digits = ("+" if number.startswith("+") else "") + re.sub(r"\D", "", number)
    warnings = [] if digits.startswith("+") else [
        _warn("tel_no_country", "without a country code (+...) the call only works inside your country")]
    return f"tel:{digits}", warnings


def _coord(value: str, what: str, limit: float) -> str:
    value = (value or "").strip().replace("٫", ".").replace(",", ".")
    try:
        x = float(value)
    except ValueError:
        raise UserError(f"type the {what} as a number, e.g. 29.3759", "coord_number", what=what) from None
    if not math.isfinite(x) or not -limit <= x <= limit:
        raise UserError(f"the {what} must be between -{limit:g} and {limit:g}", "coord_range",
                        what=what, limit=f"{limit:g}")
    return f"{x:.6f}".rstrip("0").rstrip(".")


def _geo(f: dict) -> tuple[str, list]:
    lat = _coord(_field(f, "lat", 40), "latitude", 90)
    lon = _coord(_field(f, "lon", 40), "longitude", 180)
    return f"geo:{lat},{lon}", []


_BUILDERS = {"text": _text, "wifi": _wifi, "vcard": _vcard, "email": _mail,
             "sms": _sms, "tel": _tel, "geo": _geo}


def _payload(kind: str, fields: dict) -> tuple[str, list]:
    builder = _BUILDERS.get(kind)
    if builder is None:
        raise UserError(f"unknown kind of code: {kind!r}", "kind_unknown", kind=str(kind))
    if not isinstance(fields, dict):
        raise UserError("fields must be an object", "fields_bad")
    return builder(fields)


def payload(kind: str, fields: dict) -> dict:
    """The text that goes into the QR code, plus warnings for the user."""
    text, warns = _payload(kind, fields)
    texts, codes = _split(warns)
    return {"payload": text, "bytes": len(text.encode("utf-8")), "warnings": texts, "warning_codes": codes}


# -- colours -----------------------------------------------------------------

def _hex(colour: str, what: str) -> str:
    m = _COLOUR.match((colour or "").strip())
    if not m:
        raise UserError(f"the {what} colour must look like #1a2b3c", "colour_bad", what=what)
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h.lower()


def _luminance(colour: str) -> float:
    def chan(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def contrast(dark: str, light: str) -> dict:
    """Contrast between the code's dark and light colours, with a verdict.

    ``level`` is "ok", "warn" (may not scan with some readers) or "bad"
    (likely will not scan); ``code`` names the message for translation.
    """
    dark, light = _hex(dark, "dark"), _hex(light, "light")
    ld, ll = _luminance(dark), _luminance(light)
    ratio = (max(ld, ll) + 0.05) / (min(ld, ll) + 0.05)
    inverted = ld > ll
    if ratio < 3:
        level, code, msg = "bad", "contrast_bad", "too little contrast: phones will likely fail to read this code"
    elif inverted:
        level, code, msg = "warn", "contrast_inverted", ("light-on-dark (inverted): many phone cameras read it, "
                                                         "but some scanner apps and older readers do not")
    elif ratio < 7:
        level, code, msg = "warn", "contrast_low", ("low contrast: it may not scan in poor light or when printed; "
                                                    "darker on lighter is safer")
    else:
        level, code, msg = "ok", "contrast_ok", "good contrast"
    return {"dark": dark, "light": light, "ratio": round(ratio, 2), "inverted": inverted,
            "level": level, "code": code, "message": msg}


# -- making the code ---------------------------------------------------------

def _options(options) -> dict:
    o = options if isinstance(options, dict) else {}
    error = str(o.get("error") or "M").upper()
    if error not in ERROR_LEVELS:
        raise UserError(f"error correction must be L, M, Q or H, not {error!r}", "level_bad", value=error)
    try:
        border = int(o.get("border", 4))
    except (TypeError, ValueError):
        raise UserError("the quiet zone must be a whole number of modules", "border_number") from None
    if not 0 <= border <= 20:
        raise UserError("the quiet zone must be between 0 and 20 modules", "border_range")
    return {"error": error, "border": border,
            "dark": _hex(o.get("dark") or "#000000", "dark"),
            "light": _hex(o.get("light") or "#ffffff", "light")}


def make(kind: str, fields: dict, options=None):
    """Build the payload and the segno QR code (never a Micro QR)."""
    text, warns = _payload(kind, fields)
    o = _options(options)
    size = len(text.encode("utf-8"))
    try:
        qr = segno.make_qr(text, error=o["error"], encoding="utf-8", boost_error=False)
    except _encoder.DataOverflowError:
        raise UserError(f"too long for a QR code at error correction {o['error']} "
                        f"({size} bytes); shorten it or choose a lower level",
                        "too_long", level=o["error"], bytes=size) from None
    return {"payload": text, "bytes": size, "warns": warns}, o, qr


def render(kind: str, fields: dict, options=None) -> dict:
    """Everything the preview shows: payload, SVG, version, warnings, contrast."""
    p, o, qr = make(kind, fields, options)
    warns = list(p["warns"])
    c = contrast(o["dark"], o["light"])
    if c["level"] != "ok":
        warns.append(_warn(c["code"], c["message"]))
    if o["border"] < 2:
        warns.append(_warn("quiet_tiny", "a quiet zone under 2 modules often stops phones from finding the code; "
                                         "4 is the standard"))
    elif o["border"] < 4:
        warns.append(_warn("quiet_small", "the standard quiet zone is 4 modules; less usually works on screens "
                                          "but leave space around it when printing"))
    if qr.version >= 25:
        warns.append(_warn("very_dense", "very dense code: cheap phone cameras will struggle; "
                                         "shorten the text or print it large"))
    elif qr.version >= 15:
        warns.append(_warn("dense", "dense code: print it at least 4 cm wide and test it with a phone"))
    texts, codes = _split(warns)
    size = qr.symbol_size(border=0)[0]
    svg = qr.svg_inline(scale=1, border=o["border"], dark=o["dark"], light=o["light"], omitsize=True)
    return {
        "payload": p["payload"],
        "bytes": p["bytes"],
        "chars": len(p["payload"]),
        "version": qr.version,
        "modules": size,
        "error": qr.error,
        "error_meaning": ERROR_LEVELS[qr.error],
        "mode": qr.mode,
        "svg": svg,
        "contrast": c,
        "warnings": texts,
        "warning_codes": codes,
    }


def _stem(kind: str, fields: dict) -> str:
    label = ""
    if kind == "wifi":
        label = fields.get("ssid") or ""
    elif kind == "vcard":
        label = " ".join(x for x in (fields.get("given"), fields.get("family")) if x)
    label = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", str(label)).strip(" .")[:40]
    return f"qr-{kind}" + (f"-{label}" if label else "")


def export_png(kind: str, fields: dict, options=None, pixels: int = 1024) -> dict:
    """PNG bytes (base64) about ``pixels`` wide, in whole pixels per module."""
    p, o, qr = make(kind, fields, options)
    try:
        pixels = int(pixels)
    except (TypeError, ValueError):
        raise UserError("the image size must be a number of pixels", "png_size_number") from None
    if not PNG_SIZES[0] <= pixels <= PNG_SIZES[1]:
        raise UserError(f"the image size must be between {PNG_SIZES[0]} and {PNG_SIZES[1]} pixels",
                        "png_size_range", min=PNG_SIZES[0], max=PNG_SIZES[1])
    total = qr.symbol_size(border=o["border"])[0]
    scale = max(1, pixels // total)
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=scale, border=o["border"], dark=o["dark"], light=o["light"])
    return {"name": _stem(kind, fields) + ".png", "data": base64.b64encode(buf.getvalue()).decode("ascii"),
            "width": scale * total, "scale": scale}


def export_svg(kind: str, fields: dict, options=None, width_mm: float = 40) -> dict:
    """SVG file (base64) sized in millimetres for print."""
    p, o, qr = make(kind, fields, options)
    try:
        width_mm = float(width_mm)
    except (TypeError, ValueError):
        raise UserError("the printed width must be a number of millimetres", "svg_mm_number") from None
    if not SVG_MM[0] <= width_mm <= SVG_MM[1]:
        raise UserError(f"the printed width must be between {SVG_MM[0]} and {SVG_MM[1]} mm",
                        "svg_mm_range", min=SVG_MM[0], max=SVG_MM[1])
    width_mm = round(width_mm, 1)
    buf = io.BytesIO()
    # one unit per module in the viewBox; the physical size goes on the root element
    qr.save(buf, kind="svg", scale=1, border=o["border"], omitsize=True,
            dark=o["dark"], light=o["light"], title="QR code")
    size = f"{width_mm:g}mm"
    svg = buf.getvalue().decode("utf-8").replace(
        "<svg ", f'<svg width="{size}" height="{size}" shape-rendering="crispEdges" ', 1)
    return {"name": _stem(kind, fields) + ".svg", "data": base64.b64encode(svg.encode("utf-8")).decode("ascii"),
            "width_mm": width_mm}


# -- printable Wi-Fi card ----------------------------------------------------

CARD_TEXT = {
    "en": {"title": "Wi-Fi", "network": "Network name", "password": "Password",
           "open": "Open network: no password", "scan": "Point your phone camera at the code to join"},
    "ar": {"title": "واي فاي", "network": "اسم الشبكة", "password": "كلمة المرور",
           "open": "شبكة مفتوحة بدون كلمة مرور", "scan": "وجّه كاميرا الهاتف إلى الرمز للاتصال بالشبكة"},
}


def _xml(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _fit(text: str, width: float, biggest: float, smallest: float = 14) -> float:
    # rough: an average glyph is ~0.6 em wide in a monospace font
    return max(smallest, min(biggest, width / max(1, 0.62 * len(text))))


def wifi_card(fields: dict, options=None, lang: str = "en") -> dict:
    """A printable card (SVG, 100 x 140 mm): network name, password, the code.

    The labels follow ``lang`` ("en" or "ar"; Arabic labels are right-to-left).
    The network name and the password are always set left-to-right, so they
    read exactly as they must be typed.
    """
    if lang not in LANGS:
        lang = "en"
    words = CARD_TEXT[lang]
    p, o, qr = make("wifi", fields, options)
    ssid = str(fields.get("ssid") or "")
    security = fields.get("security") or "WPA"
    password = "" if security == "nopass" else str(fields.get("password") or "")
    w, h = 600, 840
    qr_svg = qr.svg_inline(scale=1, border=o["border"], dark=o["dark"], light=o["light"], omitsize=True)
    qr_svg = qr_svg.replace("<svg ", '<svg x="110" y="250" width="380" height="380" shape-rendering="crispEdges" ', 1)
    sans = "system-ui, -apple-system, 'Segoe UI', Tahoma, 'Geeza Pro', 'Noto Sans Arabic', sans-serif"
    mono = "ui-monospace, 'Cascadia Mono', Menlo, Consolas, 'Noto Sans Arabic', monospace"
    # labels: in the card's language and direction; values: always left-to-right
    label = f'font-family="{sans}" text-anchor="middle" direction="{"rtl" if lang == "ar" else "ltr"}"'
    value = 'text-anchor="middle" direction="ltr" unicode-bidi="embed"'
    ssid_size = _fit(ssid, 520, 40)
    if password:
        pw_size = _fit(password, 540, 46)
        pw_block = (f'<text x="300" y="690" {label} font-size="20" fill="#555">{_xml(words["password"])}</text>'
                    f'<text x="300" y="{730 + pw_size * 0.35:.0f}" font-family="{mono}" font-size="{pw_size:.1f}" '
                    f'font-weight="700" fill="#111" {value}>{_xml(password)}</text>')
    else:
        pw_block = f'<text x="300" y="720" {label} font-size="26" fill="#555">{_xml(words["open"])}</text>'
    svg = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="140mm" viewBox="0 0 {w} {h}" '
        f'xml:lang="{lang}">'
        f'<title>{_xml(words["title"])}: {_xml(ssid)}</title>'
        f'<rect width="{w}" height="{h}" fill="#fff"/>'
        f'<rect x="12" y="12" width="{w - 24}" height="{h - 24}" rx="28" fill="none" stroke="#bbb" stroke-width="3" stroke-dasharray="10 8"/>'
        f'<text x="300" y="92" {label} font-size="46" font-weight="700" fill="#111">{_xml(words["title"])}</text>'
        f'<text x="300" y="150" {label} font-size="20" fill="#555">{_xml(words["network"])}</text>'
        f'<text x="300" y="{190 + ssid_size * 0.3:.0f}" font-family="{sans}" font-size="{ssid_size:.1f}" font-weight="600" '
        f'fill="#111" {value}>{_xml(ssid)}</text>'
        f'{qr_svg}{pw_block}'
        f'<text x="300" y="800" {label} font-size="17" fill="#777">{_xml(words["scan"])}</text>'
        '</svg>'
    )
    data = svg.encode("utf-8")
    return {"name": _stem("wifi", fields) + "-card.svg", "svg": svg, "lang": lang,
            "data": base64.b64encode(data).decode("ascii")}


# -- files -------------------------------------------------------------------

def save_bytes(path: str, data_b64: str, overwrite: bool = False) -> dict:
    """Write a file. Refuses to replace an existing file unless ``overwrite``
    (the window passes True only for a path the user picked in a save dialog)."""
    if not path or not isinstance(path, str):
        raise UserError("choose where to save the file", "save_no_path")
    try:
        data = base64.b64decode(data_b64 or "", validate=True)
    except ValueError:
        raise UserError("the file data is damaged", "save_damaged") from None
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(os.path.dirname(path)):
        raise UserError("that folder does not exist", "save_no_folder")
    if os.path.isdir(path):
        raise UserError("that is a folder; give a file name", "save_is_folder")
    try:
        with open(path, "wb" if overwrite else "xb") as fh:
            fh.write(data)
    except FileExistsError:
        raise UserError("a file with that name already exists; choose another name", "save_exists") from None
    except OSError as exc:
        reason = exc.strerror or str(exc)
        raise UserError(f"could not save: {reason}", "save_failed", reason=reason) from None
    return {"path": path, "bytes": len(data)}


# -- update check (only when the user clicks) --------------------------------

def parse_version(text) -> tuple[int, ...]:
    """'v0.10.2' -> (0, 10, 2). Raises ValueError for anything else."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+){0,3})(?:[-+][0-9A-Za-z.-]*)?", str(text or "").strip())
    if not m:
        raise ValueError(f"not a version: {text!r}")
    parts = [int(x) for x in m.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_release_url(url) -> bool:
    return isinstance(url, str) and bool(_RELEASE_PAGE.match(url))


def _fetch_latest(timeout: float = 10) -> bytes:
    req = urllib.request.Request(LATEST_API, headers={
        "User-Agent": f"qrmint/{__version__}",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read(256 * 1024)


def check_update() -> dict:
    """Ask GitHub for the latest release, once. Never raises anything but UserError."""
    try:
        raw = _fetch_latest()
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (403, 429):
            raise UserError("could not check: GitHub is limiting requests; try again later",
                            "update_rate_limited") from None
        if exc.code == 404:
            raise UserError("could not check: no release has been published yet", "update_no_release") from None
        raise UserError(f"could not check: GitHub answered {exc.code}", "update_http", status=exc.code) from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError):
        raise UserError("could not check: no connection to GitHub (are you offline?)", "update_offline") from None
    try:
        data = json.loads(raw.decode("utf-8"))
        tag = data["tag_name"]
        latest = parse_version(tag)
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
        raise UserError("could not check: GitHub sent an unexpected answer", "update_bad_reply") from None
    current = parse_version(__version__)
    url = data.get("html_url")
    if not is_release_url(url):
        url = f"{RELEASES_URL}/latest"
    return {
        "current": __version__,
        "latest": ".".join(str(x) for x in latest),
        "newer": latest > current,
        "url": url,
    }


def open_release(url: str) -> dict:
    """Open this app's release page in the default browser; no other address."""
    if not is_release_url(url):
        raise UserError("only the qrmint release page on GitHub can be opened from here", "url_refused")
    webbrowser.open(url)
    return {"opened": url}


# -- dispatch ----------------------------------------------------------------

def versions() -> dict:
    return {"qrmint": __version__, "segno": segno.__version__}


def levels() -> dict:
    return dict(ERROR_LEVELS)


class Api:
    """One object per window."""

    def __init__(self) -> None:
        self._table = {
            "payload": payload,
            "render": render,
            "contrast": contrast,
            "export_png": export_png,
            "export_svg": export_svg,
            "wifi_card": wifi_card,
            "levels": levels,
            "versions": versions,
            "check_update": check_update,
            "open_release": open_release,
        }

    def dispatch(self, name: str, args) -> dict:
        """Run one call; errors come back as ``{"error": message, "code": ..., "params": {...}}``."""
        fn = self._table.get(name)
        if fn is None:
            return {"error": f"unknown call {name!r}", "code": "call_unknown"}
        if not isinstance(args, list):
            return {"error": "arguments must be a list", "code": "args_bad"}
        try:
            return {"result": fn(*args)}
        except UserError as exc:
            return {"error": str(exc), "code": exc.code, "params": exc.params}
        except TypeError as exc:
            return {"error": f"bad arguments for {name}: {exc}", "code": "args_bad"}
        except Exception as exc:  # a library bug must not close the window
            return {"error": f"{type(exc).__name__}: {exc}", "code": "internal"}
