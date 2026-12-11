"""Constants and the settings file (%APPDATA%\\OmarchyAppleDevGUI\\config.json)."""
import json
import os
import re
from pathlib import Path


APP_TITLE = "Omarchy Apple Dev GUI"
APP_VERSION = "0.1.7"  # semver; bump together with CHANGELOG.md and a git tag vX.Y.Z (see README.md)
REPO_URL = "https://github.com/bakhadev/omarchy-apple-dev-gui"
NOWIN = 0x08000000  # CREATE_NO_WINDOW
CFG_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "OmarchyAppleDevGUI"
OLD_CFG_FILE = CFG_DIR.parent / "OmarchyAppleDev" / "config.json"  # pre-0.1 location, migrated once
CFG_FILE = CFG_DIR / "config.json"
GUI_DIR = Path(__file__).resolve().parent.parent  # the folder with app.py
DEFAULTS = {
    "distro": "archlinux", "user": "", "repo": "~/omarchy-apple-dev", "projects_root": "~",
    "asc_key_id": "", "asc_issuer_id": "", "asc_key_path": "", "last_project": "",
    "extra_projects": [],  # Linux paths of projects opened with “Open project…”, outside the projects folder
}
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
APPLE_VID = "05ac"
ICONSET_REL = "Resources/Assets.xcassets/AppIcon.appiconset"
FL_ICONSET = "ios/Runner/Assets.xcassets/AppIcon.appiconset"
FL_INFO = "ios/Runner/Info.plist"
FL_PBX = "ios/Runner.xcodeproj/project.pbxproj"
ASC_URL = "https://appstoreconnect.apple.com/apps"
BUNDLE_RE = r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+"


CFG_LOAD_ERROR = ""  # set by load_cfg when config.json was unreadable; the app shows it in the log


def load_cfg():
    """Settings with defaults. A broken config.json is kept as config.json.bak (not silently replaced) and
    CFG_LOAD_ERROR says so."""
    global CFG_LOAD_ERROR
    cfg = dict(DEFAULTS, extra_projects=[])  # a list of its own, not the one in DEFAULTS
    src = CFG_FILE if CFG_FILE.exists() else OLD_CFG_FILE
    if not src.exists():
        return cfg
    try:
        data = json.loads(src.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        bak = src.with_name(src.name + ".bak")
        try:
            os.replace(src, bak)
            CFG_LOAD_ERROR = f"Settings file was unreadable ({e}); started with defaults. Old file: {bak}"
        except OSError:
            CFG_LOAD_ERROR = f"Settings file was unreadable ({e}); started with defaults: {src}"
        return cfg
    cfg.update(data)
    extra = cfg["extra_projects"]
    cfg["extra_projects"] = [x for x in extra if isinstance(x, str) and x] if isinstance(extra, list) else []
    if src is OLD_CFG_FILE:
        save_cfg(cfg)
    return cfg


def save_cfg(cfg):
    """Write to a temporary file and swap it in: an interrupted write never leaves a half-written config."""
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CFG_FILE.with_name(CFG_FILE.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(cfg, indent=2, ensure_ascii=False))
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, CFG_FILE)
