"""設定をファイルに覚えておく"""
import json
import os
from pathlib import Path

from winapi import MAX_FADE

DEFAULTS = {"auto": True, "show_all": False, "fade": 0, "key": None, "tray": False,
            "tray_told": False}


def default_path():
    return Path(os.environ.get("APPDATA") or Path.home()) / "PiPLock" / "settings.json"


def valid(name, value):
    if name == "fade":
        return type(value) is int and 0 <= value <= MAX_FADE
    if name == "key":
        return value is None or (isinstance(value, dict) and type(value.get("mod")) is int
                                 and type(value.get("vk")) is int and isinstance(value.get("name"), str))
    return type(value) is bool


class Store:
    def __init__(self, path=None):
        self.path = Path(path or default_path())
        self.data = dict(DEFAULTS)
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.data.update({k: v for k, v in saved.items() if k in DEFAULTS and valid(k, v)})
        except (OSError, ValueError, AttributeError):
            pass  # ファイルがない・壊れているときは初期設定で始める

    def set(self, name, value):
        self.data[name] = value
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            pass  # 保存できなくても、そのまま使えるようにする
