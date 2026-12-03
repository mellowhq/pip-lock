"""Windowsの窓を操作する部分（固定、透明度、移動、ショートカットキー）"""
import ctypes
import threading

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x00000002
MAX_FADE = 80  # 透明度の上限。これより薄くすると見失う
CORNERS = (("tl", "左上"), ("tr", "右上"), ("bl", "左下"), ("br", "右下"))

# ブラウザが小窓につけるタイトル（空白や記号を除いて比べる）
PIP_TITLES = {"pictureinpicture", "ピクチャーインピクチャー", "ピクチャインピクチャ"}


def is_pip_title(title):
    plain = "".join(c for c in title.lower() if c not in " -‐・　")
    return plain in PIP_TITLES


class WinApi:
    """Windowsの窓を調べたり、設定を変えたりする部分。"""

    def __init__(self):
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        long_ptr = ctypes.c_ssize_t
        self.proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        u.EnumWindows.argtypes = [self.proc_type, wintypes.LPARAM]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.IsWindow.argtypes = [wintypes.HWND]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.get_long = getattr(u, "GetWindowLongPtrW", u.GetWindowLongW)
        self.set_long = getattr(u, "SetWindowLongPtrW", u.SetWindowLongW)
        self.get_long.argtypes = [wintypes.HWND, ctypes.c_int]
        self.get_long.restype = long_ptr
        self.set_long.argtypes = [wintypes.HWND, ctypes.c_int, long_ptr]
        self.set_long.restype = long_ptr
        u.SetLayeredWindowAttributes.argtypes = [
            wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
        u.GetLayeredWindowAttributes.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.COLORREF),
            ctypes.POINTER(wintypes.BYTE), ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.MonitorFromWindow.restype = wintypes.HANDLE

        class MonitorInfo(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                        ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

        u.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT]
        self.types, self.monitor_info = wintypes, MonitorInfo
        self.u = u

    def windows(self):
        found = []

        def each(hwnd, _):
            if self.u.IsWindowVisible(hwnd):
                text = ctypes.create_unicode_buffer(512)
                self.u.GetWindowTextW(hwnd, text, 512)
                if text.value:
                    found.append((hwnd, text.value))
            return True

        self.u.EnumWindows(self.proc_type(each), 0)
        return found

    def exists(self, hwnd):
        return bool(self.u.IsWindow(hwnd))

    def get_style(self, hwnd):
        return self.get_long(hwnd, GWL_EXSTYLE)

    def set_style(self, hwnd, style):
        ctypes.set_last_error(0)
        old = self.set_long(hwnd, GWL_EXSTYLE, style)
        return not (old == 0 and ctypes.get_last_error())

    def get_alpha(self, hwnd):
        """今の濃さの設定を (色, 濃さ, 種類) で返す。読めない窓は None"""
        t = self.types
        key, alpha, flags = t.COLORREF(), t.BYTE(), t.DWORD()
        if not self.u.GetLayeredWindowAttributes(
                hwnd, ctypes.byref(key), ctypes.byref(alpha), ctypes.byref(flags)):
            return None
        return key.value, alpha.value & 0xFF, flags.value

    def set_alpha(self, hwnd, alpha, key=0, flags=LWA_ALPHA):
        return bool(self.u.SetLayeredWindowAttributes(hwnd, key, alpha, flags))

    def window_rect(self, hwnd):
        r = self.types.RECT()
        if not self.u.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top, r.right, r.bottom

    def work_area(self, hwnd):
        """その窓がある画面の、タスクバーを除いた範囲"""
        info = self.monitor_info()
        info.size = ctypes.sizeof(info)
        monitor = self.u.MonitorFromWindow(hwnd, 2)  # 2 = いちばん近い画面
        if not self.u.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        w = info.work
        return w.left, w.top, w.right, w.bottom

    def move(self, hwnd, x, y):
        # 大きさ・重なり順は変えず、操作の対象も奪わない
        return bool(self.u.SetWindowPos(hwnd, None, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010))


def corner_position(rect, area, corner, margin=20):
    width, height = rect[2] - rect[0], rect[3] - rect[1]
    x = area[0] + margin if corner[1] == "l" else area[2] - width - margin
    y = area[1] + margin if corner[0] == "t" else area[3] - height - margin
    return x, y


class Locker:
    def __init__(self, api):
        self.api = api
        self.changed = {}  # 窓の番号 -> このツールが変えた内容
        self.fade = 0      # 固定中の小窓の透明度（%）

    def is_locked(self, hwnd):
        return bool(self.api.get_style(hwnd) & WS_EX_TRANSPARENT)

    def alpha(self):
        return round(255 * (100 - self.fade) / 100)

    def lock(self, hwnd):
        style = self.api.get_style(hwnd)
        if style & WS_EX_TRANSPARENT:
            return True
        add = (WS_EX_TRANSPARENT | WS_EX_LAYERED) & ~style
        # もともと重ね表示用の窓なら、あとで戻せるように今の濃さを覚える
        saved = None if add & WS_EX_LAYERED else self.api.get_alpha(hwnd)
        if not self.api.set_style(hwnd, style | add):
            return False
        # 「重ね表示用の窓」に変えた直後は、濃さを指定しないと見えなくなることがある
        if add & WS_EX_LAYERED and not self.api.set_alpha(hwnd, self.alpha()):
            self.api.set_style(hwnd, style)
            return False
        if not self.is_locked(hwnd):
            return False
        self.changed[hwnd] = {"add": add, "saved": saved}
        self.apply_fade(hwnd)
        return True

    def can_fade(self, hwnd):
        change = self.changed.get(hwnd)
        return bool(change and (change["add"] & WS_EX_LAYERED or change["saved"]))

    def apply_fade(self, hwnd):
        if not self.can_fade(hwnd):
            return
        saved = self.changed[hwnd]["saved"]
        if saved is None:
            self.api.set_alpha(hwnd, self.alpha())
        elif self.fade:
            self.api.set_alpha(hwnd, self.alpha(), saved[0], saved[2] | LWA_ALPHA)
        else:
            self.api.set_alpha(hwnd, saved[1], saved[0], saved[2])

    def set_fade(self, percent):
        self.fade = max(0, min(MAX_FADE, int(percent)))
        for hwnd in list(self.changed):
            if self.api.exists(hwnd):
                self.apply_fade(hwnd)

    def unlock(self, hwnd):
        # 前回戻せなかった窓は、すり抜けの設定だけ外す
        change = self.changed.pop(hwnd, {"add": WS_EX_TRANSPARENT, "saved": None})
        if self.api.exists(hwnd):
            if change["saved"]:
                key, alpha, flags = change["saved"]
                self.api.set_alpha(hwnd, alpha, key, flags)
            self.api.set_style(hwnd, self.api.get_style(hwnd) & ~change["add"])

    def unlock_all(self):
        for hwnd in list(self.changed):
            self.unlock(hwnd)

    def move_to(self, hwnd, corner):
        rect, area = self.api.window_rect(hwnd), self.api.work_area(hwnd)
        return bool(rect and area) and self.api.move(hwnd, *corner_position(rect, area, corner))

    def targets(self, show_all, skip_titles=()):
        """一覧に出す窓。ふだんは小窓だけ、show_allなら最前面の窓すべて。"""
        result = []
        for hwnd, title in self.api.windows():
            if title in skip_titles:
                continue
            pip = is_pip_title(title)
            top = self.api.get_style(hwnd) & WS_EX_TOPMOST
            if pip or hwnd in self.changed or (show_all and top):
                result.append((hwnd, title, pip))
        return result


class Hotkeys:
    """Windows標準のショートカットキー登録（RegisterHotKey）を別の流れで待ち受ける"""

    def __init__(self, pressed):
        self.pressed = pressed
        self.thread = None
        self.thread_id = None

    def start(self, key):
        """key は {"mod", "vk"}。登録できなければ False"""
        self.stop()
        if not key:
            return True
        ready, result = threading.Event(), []

        def run():
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
            # 0x4000 = 押しっぱなしで何度も反応させない
            ok = bool(user32.RegisterHotKey(None, 1, key["mod"] | 0x4000, key["vk"]))
            result.append(ok)
            ready.set()
            if not ok:
                return
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    self.pressed()
            user32.UnregisterHotKey(None, 1)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(2)
        return bool(result and result[0])

    def stop(self):
        if self.thread and self.thread.is_alive():
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)  # WM_QUIT
            self.thread.join(2)
        self.thread = None
