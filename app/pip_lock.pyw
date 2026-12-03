"""PiP固定ツール: ブラウザの小窓をクリックがすり抜ける状態にする。"""
import ctypes
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox

import updater
from version import VERSION

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x00000002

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

    def make_opaque(self, hwnd):
        return bool(self.u.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA))


class Locker:
    def __init__(self, api):
        self.api = api
        self.added = {}  # 窓の番号 -> このツールが足した設定

    def is_locked(self, hwnd):
        return bool(self.api.get_style(hwnd) & WS_EX_TRANSPARENT)

    def lock(self, hwnd):
        style = self.api.get_style(hwnd)
        if style & WS_EX_TRANSPARENT:
            return True
        add = (WS_EX_TRANSPARENT | WS_EX_LAYERED) & ~style
        if not self.api.set_style(hwnd, style | add):
            return False
        # 「重ね表示用の窓」に変えた直後は、濃さを指定しないと見えなくなることがある
        if add & WS_EX_LAYERED and not self.api.make_opaque(hwnd):
            self.api.set_style(hwnd, style)
            return False
        if not self.is_locked(hwnd):
            return False
        self.added[hwnd] = add
        return True

    def unlock(self, hwnd):
        # 前回戻せなかった窓は、すり抜けの設定だけ外す
        add = self.added.pop(hwnd, WS_EX_TRANSPARENT)
        if self.api.exists(hwnd):
            self.api.set_style(hwnd, self.api.get_style(hwnd) & ~add)

    def unlock_all(self):
        for hwnd in list(self.added):
            self.unlock(hwnd)

    def targets(self, show_all, skip_titles=()):
        """一覧に出す窓。ふだんは小窓だけ、show_allなら最前面の窓すべて。"""
        result = []
        for hwnd, title in self.api.windows():
            if title in skip_titles:
                continue
            pip = is_pip_title(title)
            top = self.api.get_style(hwnd) & WS_EX_TOPMOST
            if pip or hwnd in self.added or (show_all and top):
                result.append((hwnd, title, pip))
        return result


APP_TITLE = "PiP固定"
BG, FG, SUB, LINE = "#f4f4f2", "#1c1c1c", "#6b6b68", "#d4d4d0"
FONT = "Yu Gothic UI"


class App:
    def __init__(self, root, locker):
        self.root, self.locker = root, locker
        self.rows = []
        self.released = set()  # 手で解除した窓は自動で固定し直さない
        self.auto = tk.BooleanVar(value=True)
        self.show_all = tk.BooleanVar(value=False)

        root.title(APP_TITLE)
        root.configure(bg=BG, padx=18, pady=16)
        root.minsize(420, 330)

        def label(text, size=10, color=FG, weight="normal"):
            return tk.Label(root, text=text, bg=BG, fg=color, anchor="w",
                            justify="left", font=(FONT, size, weight))

        def check(text, var):
            return tk.Checkbutton(root, text=text, variable=var, bg=BG, fg=FG,
                                  activebackground=BG, anchor="w", font=(FONT, 10),
                                  command=self.refresh)

        label("固定した小窓は、クリックしても反応せず、下の画面に届きます。",
              9, SUB).pack(fill="x")
        self.list = tk.Listbox(root, height=6, font=(FONT, 10), bg="white", fg=FG,
                               relief="flat", highlightthickness=1,
                               highlightbackground=LINE, activestyle="none",
                               exportselection=False)
        self.list.pack(fill="both", expand=True, pady=(10, 10))
        self.list.bind("<Double-Button-1>", lambda e: self.toggle())
        self.button = tk.Button(root, text="固定する / 解除する", command=self.toggle,
                                font=(FONT, 11, "bold"), bg=FG, fg="white",
                                activebackground="#3a3a3a", activeforeground="white",
                                relief="flat", pady=6)
        self.button.pack(fill="x")
        check("小窓が出たら自動で固定する", self.auto).pack(fill="x", pady=(10, 0))
        check("一覧に出ないとき：最前面の窓をすべて表示", self.show_all).pack(fill="x")
        self.status = label("", 9, SUB)
        self.status.pack(fill="x", pady=(8, 0))
        label(f"バージョン {VERSION}", 8, SUB).pack(fill="x", pady=(6, 0))

        self.events = queue.Queue()  # 裏で動く更新の処理からの知らせ
        self.found = None
        self.updating = False
        self.update_button = tk.Button(root, command=self.start_update, font=(FONT, 10),
                                       bg="white", fg=FG, relief="solid", bd=1, pady=4)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()
        threading.Thread(target=self.check_update, daemon=True).start()
        self.watch_update()

    def check_update(self):
        try:
            found = updater.check()
            if found:
                self.events.put(("found", found))
        except Exception:
            pass  # ネットにつながらないときは、そのまま使えるようにする

    def start_update(self):
        if self.updating or not self.found:
            return
        self.updating = True
        self.button.config(state="disabled")
        self.list.config(state="disabled")
        self.update_button.config(state="disabled", text="ダウンロード中")
        threading.Thread(target=self.fetch_update, daemon=True).start()

    def fetch_update(self):
        try:
            path = updater.download(self.found[1], self.found[2],
                                    lambda p: self.events.put(("progress", p)))
            self.events.put(("ready", path))
        except Exception as error:
            self.events.put(("failed", str(error)))

    def watch_update(self):
        while not self.events.empty():
            kind, value = self.events.get()
            if kind == "found":
                self.found = value
                self.update_button.config(text=f"{value[0]} に更新する")
                self.update_button.pack(fill="x", pady=(8, 0))
                self.root.geometry("")  # ボタンの分だけ窓を広げる
            elif kind == "progress":
                self.update_button.config(text=f"ダウンロード中 {value}%")
            elif kind == "ready":
                try:
                    subprocess.Popen([str(value), "/SILENT"])
                except OSError as error:
                    self.update_failed(str(error))
                else:
                    self.close()
                    return
            else:
                self.update_failed(value)
        self.root.after(200, self.watch_update)

    def update_failed(self, reason):
        self.updating = False
        self.button.config(state="normal")
        self.list.config(state="normal")
        self.update_button.config(state="normal", text="もう一度更新する")
        messagebox.showerror(APP_TITLE, f"更新できませんでした。\n{reason}")

    def refresh(self):
        selected = self.selected()
        self.rows = self.locker.targets(self.show_all.get(), (APP_TITLE,))
        alive = {r[0] for r in self.rows}
        self.released &= alive
        if self.auto.get():
            for hwnd, _, pip in self.rows:
                if pip and hwnd not in self.released and not self.locker.is_locked(hwnd):
                    if not self.locker.lock(hwnd):
                        self.released.add(hwnd)
                        self.status.config(text="固定できない窓がありました。")
        self.list.delete(0, "end")
        for i, (hwnd, title, _) in enumerate(self.rows):
            state = "固定中" if self.locker.is_locked(hwnd) else "未固定"
            self.list.insert("end", f"  [{state}]  {title}")
            if hwnd == selected:
                self.list.selection_set(i)
        if self.rows and not self.list.curselection():
            self.list.selection_set(0)
        if not self.rows:
            self.status.config(text="小窓が見つかりません。ブラウザで小窓を開いてください。")
        elif self.status.cget("text").startswith("小窓が"):
            self.status.config(text="")

    def selected(self):
        pick = self.list.curselection()
        return self.rows[pick[0]][0] if pick and pick[0] < len(self.rows) else None

    def toggle(self):
        if self.updating:
            return
        hwnd = self.selected()
        if hwnd is None:
            return
        if self.locker.is_locked(hwnd):
            self.locker.unlock(hwnd)
            self.released.add(hwnd)
            self.status.config(text="解除しました。ドラッグで動かせます。")
        elif self.locker.lock(hwnd):
            self.released.discard(hwnd)
            self.status.config(text="固定しました。")
        else:
            self.status.config(text="この窓は固定できませんでした。")
        self.refresh()

    def tick(self):
        if not self.updating:
            self.refresh()
        self.root.after(1500, self.tick)

    def close(self):
        self.locker.unlock_all()
        self.root.destroy()


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows専用です")
    root = tk.Tk()
    try:
        App(root, Locker(WinApi()))
    except Exception as error:
        messagebox.showerror(APP_TITLE, str(error))
        raise
    root.mainloop()


if __name__ == "__main__":
    main()
