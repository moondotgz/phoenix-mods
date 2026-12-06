#!/usr/bin/env python3
"""Phoenix Mods control panel: toggle plugins, edit options, launch/stop modded Discord.

    python3 gui.py             open the control panel
    python3 gui.py --install   add the app-menu / Start-menu / ~/Applications entry, then open
"""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QTimer, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDesktopServices, QIcon  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from mods import config as C  # noqa: E402
from mods import system as S  # noqa: E402

LAUNCHER = os.path.join(S.REPO, "launcher.py")
PIDFILE = os.path.join(C.STATE_DIR, "launch.pid")
PROXY_LOG = os.path.join(C.STATE_DIR, "mitmdump.log")


def launcher_alive() -> bool:
    try:
        with open(PIDFILE) as f:
            return S.pid_alive(int(f.read().strip()))
    except (OSError, ValueError):
        return False


def tail(path: str, n: int) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 64 * 1024))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []


class OptionsPage(QWidget):
    def __init__(self, section: dict, values: dict, on_change, extra: QWidget | None = None):
        super().__init__()
        self.section, self.on_change = section, on_change
        outer = QVBoxLayout(self)
        outer.addWidget(QLabel(f"<h2>{section['name']}</h2>"))
        desc = QLabel(section["desc"])
        desc.setWordWrap(True)
        outer.addWidget(desc)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        for o in section["options"]:
            w = self._widget(o, values.get(o["key"], o["default"]))
            label = QLabel(o["label"])
            if o["help"]:
                label.setToolTip(o["help"])
                w.setToolTip(o["help"])
            form.addRow(label, w)
            if o["help"]:
                hint = QLabel(f"<small>{o['help']}</small>")
                hint.setWordWrap(True)
                hint.setEnabled(False)
                hint.setMinimumWidth(320)
                form.addRow("", hint)
        if not section["options"]:
            form.addRow(QLabel("<i>No options.</i>"))
        outer.addLayout(form)
        if extra is not None:
            outer.addWidget(extra)
        outer.addStretch(1)

    def _widget(self, o: dict, value):
        key, kind = o["key"], o["kind"]
        emit = lambda v: self.on_change(self.section["id"], key, v)
        if kind == "bool":
            w = QCheckBox()
            w.setChecked(bool(value))
            w.toggled.connect(emit)
        elif kind == "int":
            w = QSpinBox()
            w.setRange(0, 1_000_000)
            w.setValue(int(value))
            w.valueChanged.connect(emit)
        elif kind == "float":
            w = QDoubleSpinBox()
            w.setRange(0.1, 3.0)
            w.setSingleStep(0.1)
            w.setValue(float(value))
            w.valueChanged.connect(emit)
        elif kind == "choice":
            w = QComboBox()
            w.addItems(o["choices"])
            w.setCurrentText(str(value))
            w.currentTextChanged.connect(emit)
        elif kind == "path":
            w = QWidget()
            row = QHBoxLayout(w)
            row.setContentsMargins(0, 0, 0, 0)
            edit = QLineEdit(str(value))
            edit.textChanged.connect(emit)
            btn = QPushButton("Browse…")

            def browse():
                if key == "discord_path":
                    p = QFileDialog.getExistingDirectory(self, o["label"], os.path.dirname(S.REPO))
                else:
                    p = QFileDialog.getOpenFileName(self, o["label"], os.path.expanduser("~"))[0]
                if p:
                    edit.setText(p)
            btn.clicked.connect(browse)
            row.addWidget(edit, 1)
            row.addWidget(btn)
        else:
            w = QLineEdit(str(value))
            if kind == "secret":
                w.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
            w.textChanged.connect(emit)
        return w


class SetupBox(QWidget):
    """Status + buttons for the one-time setup steps."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 12, 0, 0)
        lay.addWidget(QLabel("<h3>Setup</h3>"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.trust_btn = QPushButton("Trust certificate…")
        self.trust_btn.clicked.connect(self.trust)
        self.untrust_btn = QPushButton("Remove certificate")
        self.untrust_btn.clicked.connect(self.untrust)
        self.route_btn = QPushButton("Set up proxy routing…")
        self.route_btn.clicked.connect(self.route)
        self.unroute_btn = QPushButton("Remove proxy routing")
        self.unroute_btn.clicked.connect(self.unroute)
        for b in (self.route_btn, self.unroute_btn):
            b.setVisible(S.needs_proxy_setup())
        menu_btn = QPushButton("Add to app menu")
        menu_btn.clicked.connect(self.menu)
        for b in (self.trust_btn, self.untrust_btn):
            b.setVisible(S.needs_trust_step())
        row.addWidget(self.trust_btn)
        row.addWidget(self.untrust_btn)
        row.addWidget(self.route_btn)
        row.addWidget(self.unroute_btn)
        row.addWidget(menu_btn)
        row.addStretch(1)
        lay.addLayout(row)
        if S.needs_trust_step():
            note = QLabel("<small>On Windows and macOS, mitmproxy's certificate has to be trusted by your user "
                          "account, so other apps you run would trust it too. Its private key never leaves "
                          "<code>~/.mitmproxy</code>; keep that folder private. You can remove it any time.</small>")
            note.setWordWrap(True)
            note.setEnabled(False)
            lay.addWidget(note)
        if S.needs_proxy_setup():
            note = QLabel("<small>macOS Phoenix ignores <code>HTTPS_PROXY</code> and uses the system proxy "
                          "settings. Proxy routing points them at a PAC file that only exists while modded "
                          "Discord runs and only sends Discord's hosts to the proxy; everything else, and "
                          "everything while Phoenix Mods isn't running, connects directly.</small>")
            note.setWordWrap(True)
            note.setEnabled(False)
            lay.addWidget(note)
        self.refresh()

    def refresh(self):
        cfg = self.window.cfg["general"]
        exe = S.find_discord(cfg["discord_path"])
        mitm = S.find_mitmdump()
        rows = [
            ("Discord Phoenix", exe or "not found: set its location above"),
            ("mitmproxy", mitm or "not installed: <code>uv tool install mitmproxy --with zstandard</code>"),
        ]
        if cfg.get("load_sunbird"):
            rows.append(("Sunbird", S.find_sunbird() or "not installed: see sunbird.tools"))
        if S.needs_trust_step():
            rows.append(("Certificate", "trusted" if S.ca_trusted() else "not trusted yet"))
        if S.needs_proxy_setup():
            rows.append(("Proxy routing", "set up" if S.proxy_setup_done(int(cfg["port"]))
                         else "not set up yet (or the port changed)"))
        ok = lambda v: not v.startswith(("not ", "<"))
        self.status.setText("<br>".join(
            f"{'✅' if ok(v) else '⚠️'} <b>{k}:</b> {v}" for k, v in rows))

    def trust(self):
        if QMessageBox.question(self, "Trust certificate",
                                "Add mitmproxy's certificate to your user's trusted certificates?\n\n"
                                "Windows shows a security warning, macOS asks for your password.") \
                != QMessageBox.StandardButton.Yes:
            return
        ok, out = S.trust_ca()
        (QMessageBox.information if ok else QMessageBox.warning)(self, "Trust certificate",
                                                                 "Done." if ok else f"Failed:\n{out}")
        self.refresh()

    def route(self):
        ok, out = S.setup_proxy(int(self.window.cfg["general"]["port"]))
        (QMessageBox.information if ok else QMessageBox.warning)(self, "Proxy routing",
                                                                 "Done." if ok else f"Failed:\n{out}")
        self.refresh()

    def unroute(self):
        ok, out = S.remove_proxy_setup()
        (QMessageBox.information if ok else QMessageBox.warning)(self, "Proxy routing",
                                                                 "Removed." if ok else f"Failed:\n{out}")
        self.refresh()

    def untrust(self):
        ok, out = S.untrust_ca()
        (QMessageBox.information if ok else QMessageBox.warning)(self, "Remove certificate",
                                                                 "Removed." if ok else f"Failed:\n{out}")
        self.refresh()

    def menu(self):
        where = S.install_menu_entry()
        QMessageBox.information(self, "App menu", f"Added:\n{where}")


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Phoenix Mods")
        if (icon := S.icon_path()):
            self.setWindowIcon(QIcon(icon))
        self.resize(1000, 740)
        self.cfg = C.load_file()
        self.save_timer = QTimer(self, singleShot=True, interval=300, timeout=self.save)

        root = QWidget()
        lay = QVBoxLayout(root)
        self.setCentralWidget(root)

        top = QHBoxLayout()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.autostart = QCheckBox("Launch with mods at login")
        self.autostart.setChecked(S.autostart_enabled())
        self.autostart.toggled.connect(S.set_autostart)
        self.launch_btn = QPushButton("Launch Discord with mods")
        self.launch_btn.clicked.connect(self.launch)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stop)
        folder_btn = QPushButton("Data folder")
        folder_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(C.DATA_DIR)))
        top.addWidget(self.status, 1)
        top.addWidget(self.autostart)
        top.addWidget(folder_btn)
        top.addWidget(self.stop_btn)
        top.addWidget(self.launch_btn)
        lay.addLayout(top)
        note = QLabel("<small>Changes apply immediately, even while Discord is running.</small>")
        note.setEnabled(False)
        lay.addWidget(note)

        split = QSplitter(Qt.Orientation.Vertical)
        plugins = QSplitter(Qt.Orientation.Horizontal)
        self.list = QListWidget()
        self.pages = QStackedWidget()

        # Settings page first (no checkbox)
        self.setup = SetupBox(self)
        item = QListWidgetItem("⚙ Settings")
        item.setData(Qt.ItemDataRole.UserRole, None)
        self.list.addItem(item)
        self.pages.addWidget(self._scroll(OptionsPage(C.GENERAL, self.cfg["general"], self.set_option, self.setup)))

        for p in C.SCHEMA:
            item = QListWidgetItem(p["name"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if self.cfg[p["id"]]["enabled"] else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, p["id"])
            item.setToolTip(p["desc"])
            self.list.addItem(item)
            self.pages.addWidget(self._scroll(OptionsPage(p, self.cfg[p["id"]], self.set_option)))
        self.list.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.list.itemChanged.connect(self.toggled)
        self.list.setCurrentRow(0 if self._needs_setup() else 1)
        self.list.setMaximumWidth(260)
        plugins.addWidget(self.list)
        plugins.addWidget(self.pages)
        plugins.setStretchFactor(1, 1)
        split.addWidget(plugins)

        tabs = QTabWidget()
        self.activity = QPlainTextEdit(readOnly=True)
        self.proxylog = QPlainTextEdit(readOnly=True)
        self.proxylog.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        tabs.addTab(self.activity, "Activity")
        tabs.addTab(self.proxylog, "Proxy log")
        split.addWidget(tabs)
        split.setSizes([500, 220])
        lay.addWidget(split, 1)

        self._last = None
        self.refresh()
        QTimer(self, interval=2000, timeout=self.refresh).start()

    @staticmethod
    def _scroll(w: QWidget) -> QScrollArea:
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setWidget(w)
        return s

    def _needs_setup(self) -> bool:
        g = self.cfg["general"]
        return not (S.find_discord(g["discord_path"]) and S.find_mitmdump() and S.ca_trusted()
                    and S.proxy_setup_done(int(g["port"])))

    # --- config
    def toggled(self, item: QListWidgetItem):
        pid = item.data(Qt.ItemDataRole.UserRole)
        if pid:
            self.set_option(pid, "enabled", item.checkState() == Qt.CheckState.Checked)

    def set_option(self, pid: str, key: str, value):
        self.cfg[pid][key] = value
        self.save_timer.start()

    def save(self):
        C.save_file(self.cfg)
        self.setup.refresh()

    # --- process control
    def launch(self):
        self.save()
        if self._needs_setup():
            self.list.setCurrentRow(0)
            QMessageBox.information(self, "Phoenix Mods", "Finish the setup steps on the Settings page first.")
            return
        if S.discord_pids():
            QMessageBox.information(self, "Phoenix Mods",
                                    "Discord is already running. Close it first, then launch it with mods.")
            return
        S.detached_python(LAUNCHER)
        self.status.setText("<b>Starting…</b>")
        QTimer.singleShot(2000, self.refresh)

    def stop(self):
        S.stop_discord()
        QTimer.singleShot(2000, self.refresh)

    # --- refresh
    def refresh(self):
        running, modded = bool(S.discord_pids()), launcher_alive()
        if running and modded:
            self.status.setText("<b style='color:#3ba55d'>●</b> Discord is running <b>with mods</b>")
        elif running:
            self.status.setText("<b style='color:#faa61a'>●</b> Discord is running <b>without mods</b>. "
                                "Close it and launch from here")
        elif modded:
            self.status.setText("<b style='color:#faa61a'>●</b> Starting…")
        else:
            self.status.setText("<b style='color:#888'>●</b> Discord isn't running")
        self.launch_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

        act, log = tail(C.ACTIVITY_LOG, 200), tail(PROXY_LOG, 300)
        key = (len(act), act[-1:], len(log), log[-1:])
        if key == self._last:
            return
        self._last = key
        lines = []
        for raw in reversed(act):
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            lines.append(f"{time.strftime('%d %b %H:%M', time.localtime(e['t']))}  {e['text']}")
        self.activity.setPlainText("\n".join(lines) or "Nothing yet. Relationship and other notifications show up here.")
        self.proxylog.setPlainText("\n".join(log))
        self.proxylog.verticalScrollBar().setValue(self.proxylog.verticalScrollBar().maximum())


def main():
    if "--install" in sys.argv:
        print("menu entry:", S.install_menu_entry())
    app = QApplication(sys.argv)
    app.setApplicationName("Phoenix Mods")
    app.setDesktopFileName("phoenix-mods")
    w = Window()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
