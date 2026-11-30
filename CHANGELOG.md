# Changelog

## 0.2.0 - 2026-12-01

- Full Arabic interface, laid out right to left, with an English / العربية
  switch. It starts in Arabic when the system language is Arabic and
  remembers the choice. Messages, warnings and counts are translated too
  (with Arabic plural forms).
- The printable Wi-Fi card follows the interface language: English labels, or
  Arabic right-to-left labels with the network name and password kept left
  to right. English cards no longer carry Arabic subtitles.
- "Check for updates" button: one request to GitHub, only when clicked.
- Error messages and warnings now carry stable codes, so the page can show
  them in either language.
- Sample content uses invented values (Cafe Guest, Maryam Example,
  example.com, 555-01xx numbers).
- Screenshots in the README.

## 0.1.0 - 2026-11-30

First version: QR codes for text and links, Wi-Fi networks (with a printable
card), contact cards (vCard 3.0), email, SMS, phone calls and locations, with
a live preview, error correction, quiet zone, colours with a contrast check,
and saving as PNG or SVG. Windows and macOS apps built by GitHub Actions.
