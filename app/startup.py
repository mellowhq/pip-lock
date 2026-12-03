"""PCの起動（サインイン）と同時に開く設定。自分のユーザーの分だけを書き換える"""
import sys

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "PiPLock"
FLAG = "--startup"  # これが付いて起動したときは最小化する


def available():
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def enabled():
    if not available():
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            winreg.QueryValueEx(key, NAME)
        return True
    except OSError:
        return False


def set_enabled(on):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        if on:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{sys.executable}" {FLAG}')
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass
