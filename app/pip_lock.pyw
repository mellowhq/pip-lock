"""PiP固定ツール: ブラウザの小窓をクリックがすり抜ける状態にする。"""
import ctypes
import queue
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

import startup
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
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ACCENT = "#e2582a"
THEMES = {
    "light": {"ink": "#1d1c1a", "paper": "#f6f5f2", "line": "#e0ddd6", "surface": "#ffffff",
              "border": "#c9c5bc", "hover": "#efede8", "sub": "#6a665e", "off": "#a5a198"},
    "dark": {"ink": "#eceae5", "paper": "#1c1b19", "line": "#34322e", "surface": "#272623",
             "border": "#4a473f", "hover": "#33312d", "sub": "#a8a399", "off": "#5d5a52"},
}
C = dict(THEMES["dark"])  # いま使っている色

STYLE = """
QWidget {{ color: {ink}; font-family: "Yu Gothic UI", "Meiryo"; font-size: 13px; }}
QLabel#sub {{ color: {sub}; font-size: 12px; }}
QLabel#title {{ font-weight: bold; }}
QLabel#big {{ font-size: 21px; font-weight: bold; }}
QFrame#rule {{ background: {line}; max-height: 1px; min-height: 1px; border: 0; }}
QScrollArea, QWidget#list {{ background: transparent; border: 0; }}
QScrollBar:vertical {{ background: transparent; width: 6px; }}
QScrollBar::handle:vertical {{ background: {border}; border-radius: 3px; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QPushButton#update {{ background: {ink}; color: {paper}; border: 0; border-radius: 6px; padding: 9px; font-weight: bold; }}
QPushButton#update:disabled {{ background: {hover}; color: {sub}; }}
QPushButton#check {{ background: {surface}; border: 1px solid {border}; border-radius: 6px; padding: 8px; }}
QPushButton#check:hover {{ background: {hover}; }}
QPushButton#check:disabled {{ color: {sub}; background: transparent; }}
QMessageBox {{ background: {paper}; }}
"""


class Light(QPushButton):
    """左上の丸ボタン。乗せると記号が出る"""

    def __init__(self, color, mark, name, action):
        super().__init__()
        self.color, self.mark = color, mark
        self.setFixedSize(14, 14)
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.clicked.connect(action)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color))
        p.drawEllipse(QRectF(0.5, 0.5, 13, 13))
        if self.underMouse():
            p.setPen(QPen(QColor(0, 0, 0, 170), 1.4))
            if self.mark == "x":
                p.drawLine(4, 4, 10, 10)
                p.drawLine(10, 4, 4, 10)
            else:
                p.drawLine(4, 7, 10, 7)


class Switch(QPushButton):
    def __init__(self, on, name):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(on)
        self.setFixedSize(46, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.45)
        p.setPen(QPen(QColor(C["ink"]), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT if self.isChecked() else C["off"]))
        p.drawRoundedRect(QRectF(1, 2, 44, 24), 12, 12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(24 if self.isChecked() else 4, 5, 18, 18))


class Row(QWidget):
    """左に名前と説明、右にスイッチ"""

    def __init__(self, title, note, on, action):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 10, 0, 10)
        row.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(1)
        self.title = QLabel(objectName="title")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.note = QLabel(note, objectName="sub")
        text.addWidget(self.title)
        text.addWidget(self.note)
        row.addLayout(text, 1)
        self.switch = Switch(on, title)
        self.switch.clicked.connect(action)
        row.addWidget(self.switch)
        self.full = title
        self.title.setToolTip(title)

    def resizeEvent(self, _):
        self.elide()

    def showEvent(self, _):
        self.elide()

    def elide(self):
        """長い窓の名前は「…」で省略する"""
        metrics = self.title.fontMetrics()
        self.title.setText(metrics.elidedText(self.full, Qt.TextElideMode.ElideRight,
                                              max(40, self.width() - 62)))


def rule():
    return QFrame(objectName="rule")


class App(QWidget):
    def __init__(self, locker):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.locker = locker
        self.released = set()  # 手で解除した窓は自動で固定し直さない
        self.auto, self.show_all = True, False
        self.rows, self.shown, self.problem = {}, None, ""
        self.events = queue.Queue()  # 裏で動く更新の処理からの知らせ
        self.found, self.updating = None, False
        self.setWindowTitle(APP_TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(380, 590)

        page = QVBoxLayout(self)
        page.setContentsMargins(20, 15, 20, 16)
        page.setSpacing(0)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(Light("#ff5f57", "x", "閉じる", self.close))
        bar.addWidget(Light("#febc2e", "-", "最小化", self.showMinimized))
        bar.addStretch()
        name = QLabel(f"{APP_TITLE}  {VERSION}", objectName="sub")
        name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bar.addWidget(name)
        page.addLayout(bar)

        page.addSpacing(22)
        self.headline = QLabel(objectName="big")
        self.detail = QLabel(objectName="sub")
        self.detail.setWordWrap(True)
        self.detail.setFixedHeight(38)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        page.addWidget(self.headline)
        page.addSpacing(4)
        page.addWidget(self.detail)
        page.addSpacing(10)
        page.addWidget(rule())

        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.viewport().setAutoFillBackground(False)
        holder = QWidget(objectName="list")
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(0)
        self.list.addStretch()
        self.area.setWidget(holder)
        holder.setAutoFillBackground(False)
        page.addWidget(self.area, 1)

        page.addWidget(rule())
        self.auto_row = Row("自動で固定", "小窓が出たらすぐ固定する", True, self.set_auto)
        self.all_row = Row("すべての最前面の窓を表示", "小窓が一覧に出ないときに使う", False, self.set_all)
        page.addWidget(self.auto_row)
        page.addWidget(self.all_row)
        note = "最小化した状態で開く" if startup.available() else "インストールした版でだけ使える"
        self.boot_row = Row("PC起動時に起動", note, startup.enabled(), self.set_startup)
        self.boot_row.setEnabled(startup.available())
        page.addWidget(self.boot_row)
        page.addSpacing(6)

        self.check_button = QPushButton("更新を確認", objectName="check")
        self.check_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_button.clicked.connect(self.manual_check)
        page.addWidget(self.check_button)

        self.update_button = QPushButton(objectName="update")
        self.update_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_button.clicked.connect(self.start_update)
        self.update_button.hide()
        page.addWidget(self.update_button)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1500)
        self.watcher = QTimer(self)
        self.watcher.timeout.connect(self.watch_update)
        self.watcher.start(200)
        self.refresh()
        threading.Thread(target=self.check_update, daemon=True).start()

    # 窓の見た目と移動
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(C["border"]), 1))
        p.setBrush(QColor(C["paper"]))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 90:
            self.windowHandle().startSystemMove()

    # 一覧
    def set_auto(self):
        self.auto = self.auto_row.switch.isChecked()
        self.refresh()

    def set_all(self):
        self.show_all = self.all_row.switch.isChecked()
        self.refresh()

    def set_startup(self):
        try:
            startup.set_enabled(self.boot_row.switch.isChecked())
        except OSError as error:
            self.boot_row.switch.setChecked(startup.enabled())
            QMessageBox.warning(self, APP_TITLE, f"自動起動を変更できませんでした。\n{error}")

    def tick(self):
        if not self.updating:
            self.refresh()

    def refresh(self):
        found = self.locker.targets(self.show_all, (APP_TITLE,))
        self.released &= {r[0] for r in found}
        if self.auto:
            for hwnd, _, pip in found:
                if pip and hwnd not in self.released and not self.locker.is_locked(hwnd):
                    if not self.locker.lock(hwnd):
                        self.released.add(hwnd)
                        self.problem = "固定できない窓がありました。"
        state = [(hwnd, title, self.locker.is_locked(hwnd)) for hwnd, title, _ in found]
        if state != self.shown:  # 変化がないときは作り直さない（ちらつき防止）
            self.shown = state
            self.build_list(state)
        count = sum(locked for _, _, locked in state)
        if count:
            self.headline.setText(f"{count}個の小窓を固定中")
            text = "クリックは下の画面に届きます。動かすときはスイッチを切ってください。"
        elif state:
            self.headline.setText("固定していません")
            text = "スイッチを入れると、小窓がクリックを素通りします。"
        else:
            self.headline.setText("小窓がありません")
            text = "ブラウザで動画をピクチャー イン ピクチャーにすると、ここに出ます。"
        self.detail.setText(self.problem or text)

    def build_list(self, state):
        while self.list.count() > 1:
            widget = self.list.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.rows = {}
        for index, (hwnd, title, locked) in enumerate(state):
            row = Row(title, "固定中" if locked else "ドラッグで動かせます", locked,
                      lambda _=False, h=hwnd: self.toggle(h))
            self.list.insertWidget(index, row)
            self.rows[hwnd] = row

    def toggle(self, hwnd):
        if self.updating:
            return
        self.problem = ""
        if self.locker.is_locked(hwnd):
            self.locker.unlock(hwnd)
            self.released.add(hwnd)
        elif self.locker.lock(hwnd):
            self.released.discard(hwnd)
        else:
            self.problem = "この窓は固定できませんでした。"
        self.shown = None
        self.refresh()

    # 更新
    def manual_check(self):
        self.check_button.setEnabled(False)
        self.check_button.setText("確認中")
        threading.Thread(target=self.check_update, args=(True,), daemon=True).start()

    def check_update(self, manual=False):
        try:
            found = updater.check()
            if found:
                self.events.put(("found", found))
            elif manual:
                self.events.put(("checked", "最新版です"))
        except Exception:
            if manual:  # 起動時の確認は、失敗しても何も出さない
                self.events.put(("checked", "確認できませんでした（もう一度押す）"))

    def set_busy(self, busy):
        self.updating = busy
        for widget in (self.area, self.auto_row, self.all_row, self.update_button):
            widget.setEnabled(not busy)

    def start_update(self):
        if self.updating or not self.found:
            return
        self.set_busy(True)
        self.update_button.setText("ダウンロード中")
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
                self.update_button.setText(f"{value[0]} に更新する")
                self.update_button.show()
                self.check_button.hide()
            elif kind == "checked":
                self.check_button.setText(value)
                self.check_button.setEnabled(True)
            elif kind == "progress":
                self.update_button.setText(f"ダウンロード中 {value}%")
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

    def update_failed(self, reason):
        self.set_busy(False)
        self.update_button.setText("もう一度更新する")
        QMessageBox.warning(self, APP_TITLE, f"更新できませんでした。\n{reason}")

    def closeEvent(self, event):
        self.timer.stop()
        self.watcher.stop()
        self.locker.unlock_all()
        event.accept()


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows専用です")
    # タスクバーでこのアプリ専用のアイコンを使わせる
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mellowhq.PiPLock")
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    if app.styleHints().colorScheme() == Qt.ColorScheme.Light:
        C.update(THEMES["light"])
    app.setStyleSheet(STYLE.format(**C))
    app.setWindowIcon(QIcon(str(APP_DIR / "icon.ico")))
    window = App(Locker(WinApi()))
    if startup.FLAG in sys.argv:
        window.showMinimized()
    else:
        window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
