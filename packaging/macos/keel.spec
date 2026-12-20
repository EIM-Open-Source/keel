# PyInstaller spec for the Keel desktop app.
#   macOS:  builds dist/Keel.app (then packaging/macos/build_dmg.sh makes the DMG)
#   others: builds dist/Keel/ (a folder app; handy for smoke tests on Linux)
# Run from the repo root:  pyinstaller --noconfirm packaging/macos/keel.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]
VERSION = next(l.split('"')[1] for l in (ROOT / "pyproject.toml").read_text().splitlines() if l.startswith("version ="))
APP = "Keel"

datas = [
    (str(ROOT / "skills"), "skills"),
    (str(ROOT / "tools"), "tools"),
    (str(ROOT / "templates"), "templates"),
    (str(ROOT / "context" / "business-profile.example.md"), "context"),
    (str(ROOT / "src" / "keel" / "web" / "static"), "keel/web/static"),
]
hiddenimports = (
    collect_submodules("keel")
    + collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli"))
    + collect_submodules("sqlalchemy.dialects.sqlite")
    + ["webview"]
    # standard-library modules that Python tools (run by the app itself) commonly use
    + ["csv", "html.parser", "urllib.request", "urllib.parse", "sqlite3", "zipfile", "email", "xml.etree.ElementTree"]
)
if sys.platform == "darwin":
    datas += collect_data_files("webview")

a = Analysis(
    [str(ROOT / "packaging" / "macos" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "anthropic", "pytest", "psycopg"],  # the app needs none of these
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP,
    console=False,  # no Terminal window; stdin/stdout still work for `mcp` mode
    argv_emulation=False,  # must stay off: Claude Desktop passes "mcp" on the command line
    icon=str(ROOT / "packaging" / "assets" / "icon.icns"),
    codesign_identity=None,
    entitlements_file=str(ROOT / "packaging" / "macos" / "entitlements.plist"),
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP}.app",
        icon=str(ROOT / "packaging" / "assets" / "icon.icns"),
        bundle_identifier="io.github.eim-open-source.keel",
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": APP,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHumanReadableCopyright": "MIT License",
        },
    )
