"""Constants and the settings file (%APPDATA%\\OmarchyAppleDevGUI\\config.json)."""
import json
import os
import re
from pathlib import Path


APP_TITLE = "Omarchy Apple Dev GUI"
APP_VERSION = "0.1.4"  # semver; bump together with CHANGELOG.md and a git tag vX.Y.Z (see README.md)
REPO_URL = "https://github.com/bakhadev/omarchy-apple-dev-gui"
NOWIN = 0x08000000  # CREATE_NO_WINDOW
CFG_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "OmarchyAppleDevGUI"
OLD_CFG_FILE = CFG_DIR.parent / "OmarchyAppleDev" / "config.json"  # pre-0.1 location, migrated once
CFG_FILE = CFG_DIR / "config.json"
GUI_DIR = Path(__file__).resolve().parent.parent  # the folder with app.py
DEFAULTS = {
    "distro": "archlinux", "user": "", "repo": "~/omarchy-apple-dev", "projects_root": "~",
    "asc_key_id": "", "asc_issuer_id": "", "asc_key_path": "", "last_project": "",
}
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
APPLE_VID = "05ac"
ICONSET_REL = "Resources/Assets.xcassets/AppIcon.appiconset"
FL_ICONSET = "ios/Runner/Assets.xcassets/AppIcon.appiconset"
FL_INFO = "ios/Runner/Info.plist"
FL_PBX = "ios/Runner.xcodeproj/project.pbxproj"
ASC_URL = "https://appstoreconnect.apple.com/apps"
BUNDLE_RE = r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+"


def load_cfg():
    cfg = dict(DEFAULTS)
    src = CFG_FILE if CFG_FILE.exists() else OLD_CFG_FILE
    try:
        cfg.update(json.loads(src.read_text(encoding="utf-8")))
        if src is OLD_CFG_FILE:
            save_cfg(cfg)
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    CFG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
