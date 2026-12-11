"""ogui.config: settings survive an unreadable file and are written in one step."""
import json

import pytest

from ogui import config


@pytest.fixture
def cfg_dir(tmp_path, monkeypatch):
    d = tmp_path / "OmarchyAppleDevGUI"
    monkeypatch.setattr(config, "CFG_DIR", d)
    monkeypatch.setattr(config, "CFG_FILE", d / "config.json")
    monkeypatch.setattr(config, "OLD_CFG_FILE", tmp_path / "OmarchyAppleDev" / "config.json")
    monkeypatch.setattr(config, "CFG_LOAD_ERROR", "")
    return d


def test_defaults_without_a_file(cfg_dir):
    assert config.load_cfg() == config.DEFAULTS
    assert config.CFG_LOAD_ERROR == ""


def test_save_and_load(cfg_dir):
    config.save_cfg(dict(config.DEFAULTS, distro="Ubuntu", asc_key_id="ABC"))
    assert config.load_cfg()["asc_key_id"] == "ABC"
    assert [p.name for p in cfg_dir.iterdir()] == ["config.json"]  # no .tmp left behind


@pytest.mark.parametrize("text", ["{broken", "[1, 2]", ""])
def test_unreadable_file_is_kept_as_bak(cfg_dir, text):
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(text, encoding="utf-8")
    assert config.load_cfg() == config.DEFAULTS
    assert (cfg_dir / "config.json.bak").read_text(encoding="utf-8") == text
    assert "config.json.bak" in config.CFG_LOAD_ERROR


def test_old_location_migrated(cfg_dir, tmp_path):
    old = tmp_path / "OmarchyAppleDev" / "config.json"
    old.parent.mkdir()
    old.write_text(json.dumps({"distro": "Old"}), encoding="utf-8")
    assert config.load_cfg()["distro"] == "Old"
    assert json.loads((cfg_dir / "config.json").read_text(encoding="utf-8"))["distro"] == "Old"


def test_extra_projects_list_is_not_shared_with_defaults(cfg_dir):
    a = config.load_cfg()
    a["extra_projects"].append("/home/me/x")
    assert config.DEFAULTS["extra_projects"] == [] and config.load_cfg()["extra_projects"] == []


@pytest.mark.parametrize("value, clean", [
    (["/a", "", 3, None, "/b"], ["/a", "/b"]),
    ("/a", []),        # hand-edited into a string
    (None, []),
])
def test_extra_projects_cleaned_on_load(cfg_dir, value, clean):
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(json.dumps({"extra_projects": value}), encoding="utf-8")
    assert config.load_cfg()["extra_projects"] == clean


def test_old_config_without_extra_projects(cfg_dir):
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(json.dumps({"distro": "archlinux"}), encoding="utf-8")
    assert config.load_cfg()["extra_projects"] == []
