# qrmint

[![Build apps](https://github.com/RealAoss/qrmint/actions/workflows/build.yml/badge.svg)](https://github.com/RealAoss/qrmint/actions/workflows/build.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A small desktop app for Windows and macOS that makes QR codes offline. It
works without internet; nothing you type leaves the computer, and the codes
it makes do not point at any server.

<p align="center"><img src="docs/screenshot-en.png" alt="qrmint making a Wi-Fi code for a network called Cafe Guest, with the printable Wi-Fi card"></p>

| Kind | What the code does when scanned |
|---|---|
| **Text or link** | Shows the text, or opens the web address. |
| **Wi-Fi network** | Joins the network without typing the password. Name, password, security (WPA/WPA2/WPA3, WEP, none), hidden network. Also saves a printable **Wi-Fi card** (10 x 14 cm: network name, the password in large text, and the code) as SVG or PNG. |
| **Contact card** | Offers to save a contact (vCard 3.0): name, phone numbers, emails, organisation, job title, website, address. Arabic names work: the card is encoded as UTF-8. |
| **Email** | Opens a new email (`mailto:`) with the address, subject and text filled in. |
| **SMS** | Opens a text message (`SMSTO:`) to a number, with the message typed in. |
| **Phone call** | Offers to call a number (`tel:`). |
| **Location** | A point on the map (`geo:`). |

For every code you can choose:

- **Error correction** L, M (default), Q or H: about 7%, 15%, 25% or 30% of the
  code can be damaged or covered and it still scans. Higher levels make a
  bigger, denser code. The level you choose is the level you get.
- **Quiet zone**, the empty margin around the code (4 modules is the standard).
- **Colours**, with a contrast check that warns when the code may not scan:
  low contrast, or light-on-dark (inverted) codes that some readers refuse.
- **PNG** at a pixel width you choose (256 to 4096), or **SVG** at a printed
  width in millimetres.

The preview is drawn live as you type, and shows the QR version, the size in
modules, and the length of the content in bytes. You can copy the exact text
that goes into the code.

## Arabic interface · العربية

The whole interface is also in Arabic, laid out right to left. Use the
*English / العربية* switch at the bottom of the sidebar; the app starts in
Arabic when the system language is Arabic, and remembers your choice. The
printable Wi-Fi card follows the same choice: an Arabic card has Arabic,
right-to-left labels, while the network name and password stay left to right,
exactly as they must be typed.

<p align="center"><img src="docs/screenshot-ar.png" alt="qrmint in Arabic, making a contact card"></p>

## Check for updates

The *Check for updates* button at the bottom of the sidebar asks GitHub for
the latest release of qrmint and tells you whether a newer version exists,
with a link to its release page. It never downloads or installs anything.

## What it does not do

- **No logo in the middle.** Covering part of a code with a picture relies on
  error correction to survive; qrmint does not do it.
- **No dynamic or trackable codes.** The content is in the code itself, not
  behind a short link on someone's server, so it cannot be changed later and
  nobody can count the scans. That is the point: nothing goes through a server.
- **Very long content makes dense codes** that cheap phone cameras struggle
  with. The app warns from QR version 15 up; keep links short and print dense
  codes large.
- **It does not read QR codes**, and it cannot test that your phone will
  read the one you made. Scan a printed code with a phone before you rely on it.
- **A Wi-Fi code contains the password as plain text.** Anyone who scans or
  photographs it can read it.
- Some details depend on the phone, not on the code: a `geo:` location opens
  in a map on most Android phones but is often shown only as text on iPhones;
  some older phones do not join WPA3-only networks from a code; text in
  scripts other than Latin is encoded as UTF-8 without an ECI marker, which
  current iPhone and Android cameras read correctly but some old scanner apps
  may not.

## Download

From the [latest release](https://github.com/RealAoss/qrmint/releases/latest):

- **Windows 10 and 11:** `qrmint-windows.exe`. Double-click it. Windows
  SmartScreen may say it protected your PC, because the app is not signed:
  choose *More info*, then *Run anyway*. The window uses Microsoft Edge
  WebView2, which Windows 10 and 11 already have.
  If **Smart App Control** is on (Windows 11: *Windows Security → App &
  browser control*), it blocks unsigned apps outright and offers no
  *Run anyway*. The app is not code-signed yet, so with Smart App Control
  on, use [Run from source](#run-from-source) instead.
- **macOS (Apple silicon, M1 and later):** `qrmint-macos-apple-silicon.zip`.
- **macOS (Intel):** `qrmint-macos-intel.zip`.

  Unzip it and move `qrmint.app` to Applications. The app is not notarised by
  Apple, so the first time macOS refuses to open it: open *System Settings →
  Privacy & Security*, scroll down and click *Open Anyway* (on older macOS,
  right-click the app and choose *Open*).

Every build is made from this repository by
[GitHub Actions](.github/workflows/build.yml), and the release page lists
which commit it came from.

## Run from source

Python 3.10 or newer:

```
pip install "qrmint[window] @ git+https://github.com/RealAoss/qrmint"
qrmint
```

Without `pywebview` (or with `qrmint --browser`) the same page opens in your
default browser, served from `127.0.0.1` only. That local server answers
only requests that carry a random token made for each run, so other web pages
cannot use it. In the browser, saved files go to your Downloads folder.

## Build the apps yourself

```
pip install . "pywebview>=5" "pyinstaller>=6.10"
pyinstaller packaging/qrmint.spec
```

The result is `dist/qrmint.exe` on Windows and `dist/qrmint.app` on macOS.
PyInstaller does not cross-compile: build the Windows app on Windows and the
macOS app on a Mac.

Tests: `python -m unittest discover -s tests`. They check the content of each
kind of code (including the escaping of Wi-Fi and vCard special characters and
that an Arabic name goes into the code as UTF-8 bytes), that each error level
is applied, the contrast check, the PNG and SVG files, the Arabic Wi-Fi card,
that every message has an Arabic text in the page, and the update check (with
the network call replaced by a stand-in, so the tests never go online). They
do not decode the finished images with a QR reader.

## Privacy

This program will not transfer any information to other networked systems
unless specifically requested by the user or the person installing or
operating it.

The only network request qrmint makes is the update check, and only when you
click *Check for updates*: one request to
`https://api.github.com/repos/RealAoss/qrmint/releases/latest`. It sends
nothing but the request itself (and the app's version in the User-Agent
header); nothing you type is in it. Nothing is sent at start-up. What you
type stays in memory, and files are saved only where you choose. The QR codes are drawn on your
computer by [segno](https://github.com/heuer/segno) (BSD licence).

## Uninstall

qrmint is not installed into the system and changes no system settings.

- **Windows:** delete `qrmint-windows.exe`.
- **macOS:** drag `qrmint.app` from Applications to the Trash.
- **From source:** `pip uninstall qrmint`.

## License

MIT
