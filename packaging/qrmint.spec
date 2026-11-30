# PyInstaller spec: one windowed app for Windows (qrmint.exe) and macOS (qrmint.app).
# Build from the repository root:  pyinstaller packaging/qrmint.spec
import re
import sys
from PyInstaller.utils.hooks import collect_submodules

root = SPECPATH + "/.."
with open(root + "/src/qrmint/__init__.py", encoding="utf-8") as fh:
    VERSION = re.search(r'__version__ = "([^"]+)"', fh.read()).group(1)
libs = ["segno"]
hidden = [m for lib in libs for m in collect_submodules(lib)]

a = Analysis(
    [root + "/packaging/launch.py"],
    pathex=[root + "/src"],
    datas=[(root + "/src/qrmint/ui", "qrmint/ui")],
    hiddenimports=hidden + ["qrmint.api", "qrmint.app"],
    excludes=["tkinter", "unittest", "pydoc"],
)
pyz = PYZ(a.pure)
icon = root + ("/packaging/qrmint.icns" if sys.platform == "darwin" else "/packaging/qrmint.ico")

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="qrmint", console=False, icon=icon)
    coll = COLLECT(exe, a.binaries, a.datas, name="qrmint")
    app = BUNDLE(
        coll,
        name="qrmint.app",
        icon=icon,
        bundle_identifier="io.github.realaoss.qrmint",
        info_plist={
            "CFBundleShortVersionString": VERSION,
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.graphics-design",
        },
    )
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="qrmint", console=False, icon=icon,
              upx=False, version=None)
