# PyInstaller spec for the Keel desktop app.
#   macOS:  builds dist/Keel.app (then packaging/macos/build_dmg.sh makes the DMG)
#   others: builds dist/Keel/ (a folder app; handy for smoke tests on Linux)
# Run from the repo root:  pyinstaller --noconfirm packaging/macos/keel.spec
#
# Another product can build its own app on top of Keel with these (all optional; see
# docs/extensions.md). Keel's own build uses none of them.
#   KEEL_BUILD_APP_NAME      app name (default Keel)
#   KEEL_BUILD_BUNDLE_ID     macOS bundle identifier
#   KEEL_BUILD_VERSION       app version (default: Keel's version)
#   KEEL_BUILD_ICON          .icns file
#   KEEL_BUILD_COPYRIGHT     shown in Finder's Get Info
#   KEEL_BUILD_EXTENSIONS    comma-separated extension modules to bundle and load at start
import json
import os
import sys
import tempfile
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parents[1]
KEEL_VERSION = next(l.split('"')[1] for l in (ROOT / "pyproject.toml").read_text().splitlines() if l.startswith("version ="))
VERSION = os.environ.get("KEEL_BUILD_VERSION") or KEEL_VERSION
APP = os.environ.get("KEEL_BUILD_APP_NAME") or "Keel"
BUNDLE_ID = os.environ.get("KEEL_BUILD_BUNDLE_ID") or "io.github.eim-open-source.keel"
ICON = os.environ.get("KEEL_BUILD_ICON") or str(ROOT / "packaging" / "assets" / "icon.icns")
COPYRIGHT = os.environ.get("KEEL_BUILD_COPYRIGHT") or "MIT License"
EXTENSIONS = [m.strip() for m in os.environ.get("KEEL_BUILD_EXTENSIONS", "").split(",") if m.strip()]

# Frozen apps don't keep package metadata reliably, so the extensions to load are written down.
build_info = Path(tempfile.mkdtemp()) / "keel-build.json"
build_info.write_text(json.dumps({"app_name": APP, "version": VERSION, "keel_version": KEEL_VERSION,
                                  "extensions": EXTENSIONS}))

datas = [
    (str(ROOT / "skills"), "skills"),
    (str(ROOT / "tools"), "tools"),
    (str(ROOT / "templates"), "templates"),
    (str(ROOT / "context" / "business-profile.example.md"), "context"),
    (str(ROOT / "src" / "keel" / "web" / "static"), "keel/web/static"),
    (str(build_info), "."),
]
for module in EXTENSIONS:
    datas += collect_data_files(module.split(".")[0])
hiddenimports = (
    collect_submodules("keel")
    + collect_submodules("mcp", filter=lambda name: not name.startswith("mcp.cli"))
    + collect_submodules("sqlalchemy.dialects.sqlite")
    + ["webview"]
    + [name for module in EXTENSIONS for name in collect_submodules(module.split(".")[0])]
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
    icon=ICON,
    codesign_identity=None,
    entitlements_file=str(ROOT / "packaging" / "macos" / "entitlements.plist"),
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP}.app",
        icon=ICON,
        bundle_identifier=BUNDLE_ID,
        version=VERSION,
        info_plist={
            "CFBundleDisplayName": APP,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHumanReadableCopyright": COPYRIGHT,
        },
    )
