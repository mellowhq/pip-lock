"""PiP固定ツール: ブラウザの小窓をクリックがすり抜ける状態にする。"""
import ctypes
import getpass
import queue
import subprocess
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

import settings
import startup
import updater
from version import VERSION
from winapi import CORNERS, MAX_FADE, Hotkeys, Locker, WinApi, is_pip_title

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
QPushButton#tab {{ background: transparent; border: 0; border-bottom: 3px solid transparent; padding: 6px 2px; color: {sub}; }}
QPushButton#tab:checked {{ color: {ink}; border-bottom-color: #e2582a; font-weight: bold; }}
QPushButton#small {{ background: {surface}; border: 1px solid {border}; border-radius: 6px; padding: 6px 10px; }}
QPushButton#small:hover {{ background: {hover}; }}
QPushButton#small:disabled {{ color: {sub}; background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {border}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; background: {ink}; border-radius: 7px; }}
QMenu {{ background: {surface}; border: 1px solid {border}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; }}
QMenu::item:selected {{ background: {hover}; }}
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


def key_from_event(e):
    """押されたキーを設定の形にする。使えない組み合わせなら理由（文字列）を返す"""
    mod, names = 0, []
    for flag, bit, name in ((Qt.KeyboardModifier.ControlModifier, 2, "Ctrl"),
                            (Qt.KeyboardModifier.AltModifier, 1, "Alt"),
                            (Qt.KeyboardModifier.ShiftModifier, 4, "Shift")):
        if e.modifiers() & flag:
            mod |= bit
            names.append(name)
    code = e.key()
    function = Qt.Key.Key_F1 <= code <= Qt.Key.Key_F24
    if code == Qt.Key.Key_F12:
        return "F12はWindowsが使うので選べません"
    if not function and not mod & 3:
        return "CtrlかAltと組み合わせるか、F1〜F11を押してください"
    label = QKeySequence(code).toString()
    if not label or not e.nativeVirtualKey():
        return "このキーは使えません"
    return {"mod": mod, "vk": e.nativeVirtualKey(), "name": "+".join(names + [label])}


class App(QWidget):
    def __init__(self, locker, store, hotkeys=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.locker, self.store = locker, store
        locker.set_fade(store.data["fade"])
        self.released = set()  # 手で解除した窓は自動で固定し直さない
        self.last = []         # ショートカットキーで解除した窓
        self.rows, self.shown, self.problem = {}, None, ""
        self.events = queue.Queue()  # 裏で動く処理からの知らせ
        self.hotkeys = hotkeys or Hotkeys(lambda: self.events.put(("hotkey", None)))
        self.found, self.updating = None, False
        self.capturing, self.quitting = False, False
        self.setWindowTitle(APP_TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(380, 580)

        page = QVBoxLayout(self)
        page.setContentsMargins(20, 15, 20, 16)
        page.setSpacing(0)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(Light("#ff5f57", "x", "閉じる", self.close))
        bar.addWidget(Light("#febc2e", "-", "最小化", self.minimize))
        bar.addStretch()
        name = QLabel(f"{APP_TITLE}  {VERSION}", objectName="sub")
        name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bar.addWidget(name)
        page.addLayout(bar)

        page.addSpacing(12)
        tabs = QHBoxLayout()
        tabs.setSpacing(18)
        self.tabs = []
        for index, text in enumerate(("固定", "設定")):
            tab = QPushButton(text, objectName="tab")
            tab.setCheckable(True)
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            tab.clicked.connect(lambda _=False, i=index: self.show_page(i))
            tabs.addWidget(tab)
            self.tabs.append(tab)
        tabs.addStretch()
        page.addLayout(tabs)
        page.addWidget(rule())

        self.pages = QStackedWidget()
        self.pages.addWidget(self.build_main())
        self.pages.addWidget(self.build_settings())
        page.addWidget(self.pages, 1)

        self.update_button = QPushButton(objectName="update")
        self.update_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_button.clicked.connect(self.start_update)
        self.update_button.hide()
        page.addSpacing(8)
        page.addWidget(self.update_button)
        self.show_page(0)

        self.tray = QSystemTrayIcon(QIcon(str(APP_DIR / "icon.ico")), self)
        self.tray.setToolTip(APP_TITLE)
        menu = QMenu(self)
        menu.addAction("開く", self.show_window)
        menu.addAction("固定と解除を切り替える", self.toggle_all)
        menu.addSeparator()
        menu.addAction("終了", self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_clicked)
        self.tray.setVisible(store.data["tray"])

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1500)
        self.watcher = QTimer(self)
        self.watcher.timeout.connect(self.watch_update)
        self.watcher.start(50)
        self.apply_key()
        self.refresh()
        threading.Thread(target=self.check_update, daemon=True).start()

    def build_main(self):
        widget = QWidget()
        col = QVBoxLayout(widget)
        col.setContentsMargins(0, 16, 0, 0)
        col.setSpacing(0)
        self.headline = QLabel(objectName="big")
        self.detail = QLabel(objectName="sub")
        self.detail.setWordWrap(True)
        self.detail.setFixedHeight(38)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        col.addWidget(self.headline)
        col.addSpacing(4)
        col.addWidget(self.detail)
        col.addSpacing(8)
        col.addWidget(rule())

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
        col.addWidget(self.area, 1)
        col.addWidget(rule())

        col.addSpacing(14)
        line = QHBoxLayout()
        line.addWidget(QLabel("固定中の透明度", objectName="title"))
        line.addStretch()
        self.fade_label = QLabel(objectName="sub")
        line.addWidget(self.fade_label)
        col.addLayout(line)
        col.addSpacing(8)
        self.fade = QSlider(Qt.Orientation.Horizontal)
        self.fade.setRange(0, MAX_FADE)
        self.fade.setValue(self.store.data["fade"])
        self.fade.setAccessibleName("固定中の透明度")
        self.fade.valueChanged.connect(self.set_fade)
        col.addWidget(self.fade)
        self.fade_label.setText(f"{self.fade.value()}%")

        col.addSpacing(16)
        col.addWidget(QLabel("四隅に移動", objectName="title"))
        col.addSpacing(8)
        corners = QHBoxLayout()
        corners.setSpacing(6)
        self.corner_buttons = {}
        for key, text in CORNERS:
            button = QPushButton(text, objectName="small")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, k=key: self.move_all(k))
            corners.addWidget(button)
            self.corner_buttons[key] = button
        col.addLayout(corners)
        return widget

    def build_settings(self):
        widget = QWidget()
        col = QVBoxLayout(widget)
        col.setContentsMargins(0, 8, 0, 0)
        col.setSpacing(0)
        data = self.store.data
        self.auto_row = Row("自動で固定", "小窓が出たらすぐ固定する", data["auto"], self.set_auto)
        self.all_row = Row("すべての最前面の窓を表示", "小窓が一覧に出ないときに使う", data["show_all"], self.set_all)
        note = "最小化した状態で開く" if startup.available() else "インストールした版でだけ使える"
        self.boot_row = Row("PC起動時に起動", note, startup.enabled(), self.set_startup)
        self.boot_row.setEnabled(startup.available())
        self.tray_row = Row("タスクトレイに入れる", "閉じても右下のアイコンに残る", data["tray"], self.set_tray)
        self.tray_row.setEnabled(QSystemTrayIcon.isSystemTrayAvailable() or data["tray"])
        for row in (self.auto_row, self.all_row, self.boot_row, self.tray_row):
            col.addWidget(row)

        col.addSpacing(6)
        col.addWidget(rule())
        col.addSpacing(14)
        col.addWidget(QLabel("固定と解除のショートカットキー", objectName="title"))
        self.key_note = QLabel(objectName="sub")
        self.key_note.setWordWrap(True)
        self.key_note.setFixedHeight(36)
        col.addSpacing(2)
        col.addWidget(self.key_note)
        col.addSpacing(4)
        line = QHBoxLayout()
        line.setSpacing(6)
        self.key_button = QPushButton(objectName="small")
        self.key_button.clicked.connect(self.begin_capture)
        self.key_clear = QPushButton("外す", objectName="small")
        self.key_clear.clicked.connect(lambda: self.save_key(None))
        line.addWidget(self.key_button, 1)
        line.addWidget(self.key_clear)
        col.addLayout(line)
        col.addStretch()

        self.check_button = QPushButton("更新を確認", objectName="check")
        self.check_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_button.clicked.connect(self.manual_check)
        col.addWidget(self.check_button)
        return widget

    def show_page(self, index):
        if self.capturing:
            self.end_capture()
        self.pages.setCurrentIndex(index)
        for i, tab in enumerate(self.tabs):
            tab.setChecked(i == index)

    # ショートカットキー
    def show_key(self, note=""):
        key = self.store.data["key"]
        self.key_button.setText(key["name"] if key else "未割り当て（押して設定）")
        self.key_clear.setEnabled(bool(key))
        self.key_note.setText(note or "どの画面を使っていても、このキーで切り替わります。")

    def apply_key(self):
        ok = self.hotkeys.start(self.store.data["key"])
        self.show_key("" if ok else "このキーは登録できませんでした。他のアプリが使っているかもしれません。")

    def begin_capture(self):
        self.hotkeys.stop()
        self.capturing = True
        self.key_button.setText("キーを押してください")
        self.key_note.setText("Escでやめます。")
        self.setFocus()
        self.grabKeyboard()

    def end_capture(self):
        self.capturing = False
        self.releaseKeyboard()
        self.apply_key()

    def keyPressEvent(self, e):
        if not self.capturing or e.key() in (Qt.Key.Key_Shift, Qt.Key.Key_Control,
                                             Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Meta):
            return
        if e.key() == Qt.Key.Key_Escape:
            self.end_capture()
            return
        key = key_from_event(e)
        if isinstance(key, str):
            self.key_note.setText(key)
        else:
            self.save_key(key)

    def save_key(self, key):
        self.capturing = False
        self.releaseKeyboard()
        if self.hotkeys.start(key):
            self.store.set("key", key)
            self.show_key()
        else:  # 登録できないキーは保存せず、前の設定に戻す
            self.hotkeys.start(self.store.data["key"])
            self.show_key(f"{key['name']} は他のアプリが使っているため、設定できませんでした。")

    def changeEvent(self, e):
        if e.type() == QEvent.Type.ActivationChange and getattr(self, "capturing", False) and not self.isActiveWindow():
            self.end_capture()
        super().changeEvent(e)

    # タスクトレイ
    def minimize(self):
        if self.store.data["tray"]:
            self.hide()
        else:
            self.showMinimized()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def tray_clicked(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def set_tray(self):
        on = self.tray_row.switch.isChecked()
        self.store.set("tray", on)
        self.tray.setVisible(on)

    def quit_app(self):
        self.quitting = True
        self.close()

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
        self.store.set("auto", self.auto_row.switch.isChecked())
        self.refresh()

    def set_all(self):
        self.store.set("show_all", self.all_row.switch.isChecked())
        self.refresh()

    def set_fade(self, value):
        self.fade_label.setText(f"{value}%")
        self.locker.set_fade(value)
        self.store.set("fade", value)

    def movable(self):
        """移動の対象。小窓と、固定している窓"""
        return [hwnd for hwnd, _, locked in self.shown or [] if locked or hwnd in self.pips]

    def move_all(self, corner):
        self.refresh()
        results = [self.locker.move_to(hwnd, corner) for hwnd in self.movable()]
        self.problem = "" if all(results) else "移動できない窓がありました。"
        self.shown = None
        self.refresh()

    def toggle_all(self):
        """固定中の窓があれば全部解除、なければ固定する"""
        if self.updating:
            return
        self.refresh()
        locked = [hwnd for hwnd, _, on in self.shown if on]
        if locked:
            self.last = locked
            for hwnd in locked:
                self.locker.unlock(hwnd)
                self.released.add(hwnd)
        else:
            listed = [hwnd for hwnd, _, _ in self.shown]
            for hwnd in [h for h in self.last if h in listed] or self.pips:
                if self.locker.lock(hwnd):
                    self.released.discard(hwnd)
        self.shown = None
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
        found = self.locker.targets(self.store.data["show_all"], (APP_TITLE,))
        self.pips = [hwnd for hwnd, _, pip in found if pip]
        self.released &= {r[0] for r in found}
        if self.store.data["auto"]:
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
        for button in self.corner_buttons.values():
            button.setEnabled(bool(self.movable()))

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
        for widget in (self.pages, self.update_button):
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
            elif kind == "hotkey":
                self.toggle_all()
            elif kind == "progress":
                self.update_button.setText(f"ダウンロード中 {value}%")
            elif kind == "ready":
                try:
                    subprocess.Popen([str(value), "/SILENT"])
                except OSError as error:
                    self.update_failed(str(error))
                else:
                    self.quit_app()
                    return
            else:
                self.update_failed(value)

    def update_failed(self, reason):
        self.set_busy(False)
        self.update_button.setText("もう一度更新する")
        QMessageBox.warning(self, APP_TITLE, f"更新できませんでした。\n{reason}")

    def closeEvent(self, event):
        if self.capturing:
            self.end_capture()
        if self.store.data["tray"] and not self.quitting:
            event.ignore()
            self.hide()
            if not self.store.data["tray_told"]:
                self.tray.showMessage(APP_TITLE, "タスクトレイで動いています。終了は右クリックから。")
                self.store.set("tray_told", True)
            return
        self.timer.stop()
        self.watcher.stop()
        self.hotkeys.stop()
        self.locker.unlock_all()
        self.tray.hide()
        event.accept()
        QApplication.quit()


def claim_instance(name, quiet):
    """すでに起動していれば、そちらに知らせて None を返す。最初の1個なら受け口を返す"""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if socket.waitForConnected(500):
        if not quiet:
            socket.write(b"show")
            socket.waitForBytesWritten(500)
        socket.disconnectFromServer()
        return None
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)
    return server


def listen_instances(server, window):
    def connected():
        while socket := server.nextPendingConnection():
            socket.readyRead.connect(lambda s=socket: (s.readAll(), window.show_window()))
            if socket.bytesAvailable():
                socket.readAll()
                window.show_window()

    server.newConnection.connect(connected)


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows専用です")
    # タスクバーでこのアプリ専用のアイコンを使わせる
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mellowhq.PiPLock")
    app = QApplication(sys.argv)
    quiet = startup.FLAG in sys.argv
    server = claim_instance(f"mellowhq.PiPLock.{getpass.getuser()}", quiet)
    if server is None:
        return
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    if app.styleHints().colorScheme() == Qt.ColorScheme.Light:
        C.update(THEMES["light"])
    app.setStyleSheet(STYLE.format(**C))
    app.setWindowIcon(QIcon(str(APP_DIR / "icon.ico")))
    window = App(Locker(WinApi()), settings.Store())
    # PCの終了やインストーラーに閉じるよう言われたときは、本当に終了する
    app.commitDataRequest.connect(lambda _: setattr(window, "quitting", True))
    listen_instances(server, window)
    if not quiet:
        window.show()
    elif not window.store.data["tray"]:
        window.showMinimized()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
