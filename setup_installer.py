# -*- coding: utf-8 -*-
"""槿篱存档 - 自制安装向导（无第三方安装工具）。

构建：
    1) 先把 dist\\槿篱存档 的内容打成 payload.zip（文件位于 zip 根目录）
    2) pyinstaller --noconfirm --onefile --windowed --name 槿篱存档_Setup ^
         --add-data "payload.zip;." setup_installer.py

运行：
    槿篱存档_Setup.exe                      图形安装向导（默认 D:\\槿篱存档）
    槿篱存档_Setup.exe --silent [目录]       静默安装（供测试/部署）
"""

import os
import subprocess
import sys
import winreg
import zipfile

APP_NAME = "槿篱存档"
APP_VERSION = "1.0.0"
APP_PUBLISHER = "槿篱"
APP_EXE = "槿篱存档.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\槿篱存档"


def payload_path():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "payload.zip")


def default_install_dir():
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        drive = f"{letter}:\\"
        if os.path.isdir(drive):
            return os.path.join(drive, APP_NAME)
    return os.path.join("C:\\", APP_NAME)


def create_shortcut(target, shortcut_path, workdir):
    try:
        import win32com.client  # type: ignore

        shell = win32com.client.Dispatch("WScript.Shell")
        link = shell.CreateShortCut(shortcut_path)
        link.TargetPath = target
        link.WorkingDirectory = workdir
        link.IconLocation = target
        link.Description = APP_NAME
        link.save()
        return True
    except Exception:
        # 退回 PowerShell 创建快捷方式
        ps = (
            "$s=New-Object -ComObject WScript.Shell;"
            f"$l=$s.CreateShortcut('{shortcut_path}');"
            f"$l.TargetPath='{target}';$l.WorkingDirectory='{workdir}';"
            f"$l.IconLocation='{target}';$l.Save()"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
                check=True,
                capture_output=True,
            )
            return True
        except Exception:
            return False


def desktop_dir():
    return os.path.join(os.path.expanduser("~"), "Desktop")


def start_menu_dir():
    return os.path.join(
        os.environ.get("APPDATA", os.path.expanduser("~")),
        r"Microsoft\Windows\Start Menu\Programs",
    )


def write_uninstall_files(install_dir, desktop_shortcut, startmenu_shortcut):
    bat_path = os.path.join(install_dir, "卸载.bat")
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        f'set "TARGET={install_dir}"',
        'echo 正在卸载 槿篱存档 ...',
        'taskkill /f /im "槿篱存档.exe" >nul 2>nul',
    ]
    if desktop_shortcut:
        lines.append(f'del /f /q "{desktop_shortcut}" >nul 2>nul')
        lines.append(
            f'del /f /q "%PUBLIC%\\Desktop\\{APP_NAME}.lnk" >nul 2>nul'
        )
    if startmenu_shortcut:
        lines.append(f'del /f /q "{startmenu_shortcut}" >nul 2>nul')
    lines += [
        f'reg delete "HKCU\\{UNINSTALL_KEY}" /f >nul 2>nul',
        'cd /d "%TEMP%"',
        'rmdir /s /q "%TARGET%" >nul 2>nul',
        'timeout /t 1 /nobreak >nul',
        'rmdir /s /q "%TARGET%" >nul 2>nul',
        'timeout /t 1 /nobreak >nul',
        'rmdir /s /q "%TARGET%" >nul 2>nul',
        "exit",
    ]
    with open(bat_path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write("\r\n".join(lines))
    return bat_path


def register_uninstall(install_dir, bat_path):
    key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    values = {
        "DisplayName": APP_NAME,
        "DisplayVersion": APP_VERSION,
        "Publisher": APP_PUBLISHER,
        "InstallLocation": install_dir,
        "DisplayIcon": os.path.join(install_dir, APP_EXE),
        "UninstallString": f'cmd.exe /c "{bat_path}"',
        "NoModify": 1,
        "NoRepair": 1,
    }
    for name, value in values.items():
        kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
        winreg.SetValueEx(key, name, 0, kind, value)
    winreg.CloseKey(key)


def perform_install(install_dir, make_desktop=True, make_startmenu=True, progress=None):
    install_dir = os.path.normpath(install_dir)
    os.makedirs(install_dir, exist_ok=True)

    archive = payload_path()
    if not os.path.isfile(archive):
        raise RuntimeError("安装包数据缺失：payload.zip")

    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        total = len(members)
        for index, member in enumerate(members, 1):
            zf.extract(member, install_dir)
            if progress and (index % 25 == 0 or index == total):
                progress(index, total, member.filename)

    app_exe = os.path.join(install_dir, APP_EXE)
    desktop_shortcut = ""
    startmenu_shortcut = ""
    if make_desktop:
        desktop_shortcut = os.path.join(desktop_dir(), f"{APP_NAME}.lnk")
        create_shortcut(app_exe, desktop_shortcut, install_dir)
    if make_startmenu:
        os.makedirs(start_menu_dir(), exist_ok=True)
        startmenu_shortcut = os.path.join(start_menu_dir(), f"{APP_NAME}.lnk")
        create_shortcut(app_exe, startmenu_shortcut, install_dir)

    bat_path = write_uninstall_files(install_dir, desktop_shortcut, startmenu_shortcut)
    register_uninstall(install_dir, bat_path)
    return app_exe


# ---------------------------------------------------------------------------
# 图形界面
# ---------------------------------------------------------------------------

def run_gui():
    from PySide6.QtCore import Qt, QThread, Signal
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    class InstallWorker(QThread):
        progress_signal = Signal(int, int)
        done_signal = Signal(str)
        error_signal = Signal(str)

        def __init__(self, target, desktop, startmenu):
            super().__init__()
            self.target = target
            self.desktop = desktop
            self.startmenu = startmenu

        def run(self):
            try:
                exe = perform_install(
                    self.target,
                    self.desktop,
                    self.startmenu,
                    progress=lambda cur, total, _name: self.progress_signal.emit(cur, total),
                )
                self.done_signal.emit(exe)
            except Exception as exc:
                self.error_signal.emit(str(exc))

    class SetupWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(f"{APP_NAME} 安装向导")
            self.setFixedSize(520, 380)
            self.worker = None
            self.installed_exe = ""

            layout = QVBoxLayout(self)
            layout.setContentsMargins(28, 24, 28, 24)
            layout.setSpacing(14)

            title = QLabel(f"🌿 {APP_NAME}")
            title.setStyleSheet(
                "font-size: 24px; font-weight: 700; color: #FFFFFF;"
                'font-family: "Noto Serif SC", "Microsoft YaHei UI", serif;'
            )
            layout.addWidget(title)
            subtitle = QLabel(f"版本 {APP_VERSION} · 游戏存档备份 / 替换 / 云同步")
            subtitle.setStyleSheet("color: #8D8073;")
            layout.addWidget(subtitle)

            layout.addSpacing(6)
            layout.addWidget(QLabel("安装位置（默认 D 盘，可修改）："))
            dir_row = QHBoxLayout()
            self.dir_edit = QLineEdit(default_install_dir())
            dir_row.addWidget(self.dir_edit, 1)
            browse = QPushButton("浏览...")
            browse.clicked.connect(self._browse)
            dir_row.addWidget(browse)
            layout.addLayout(dir_row)

            self.desktop_cb = QCheckBox("创建桌面快捷方式")
            self.desktop_cb.setChecked(True)
            self.startmenu_cb = QCheckBox("创建开始菜单快捷方式")
            self.startmenu_cb.setChecked(True)
            layout.addWidget(self.desktop_cb)
            layout.addWidget(self.startmenu_cb)

            self.progress = QProgressBar()
            self.progress.setRange(0, 100)
            self.progress.setVisible(False)
            layout.addWidget(self.progress)
            self.status = QLabel("点击【安装】开始。")
            self.status.setStyleSheet("color: #8D8073;")
            self.status.setWordWrap(True)
            layout.addWidget(self.status)

            layout.addStretch(1)
            btn_row = QHBoxLayout()
            btn_row.addStretch(1)
            self.cancel_btn = QPushButton("取消")
            self.cancel_btn.clicked.connect(self.close)
            btn_row.addWidget(self.cancel_btn)
            self.install_btn = QPushButton("安装")
            self.install_btn.setObjectName("PrimaryBtn")
            self.install_btn.clicked.connect(self._install)
            btn_row.addWidget(self.install_btn)
            self.run_btn = QPushButton("运行并关闭")
            self.run_btn.setObjectName("PrimaryBtn")
            self.run_btn.setVisible(False)
            self.run_btn.clicked.connect(self._run_and_close)
            btn_row.addWidget(self.run_btn)
            layout.addLayout(btn_row)

        def _browse(self):
            path = QFileDialog.getExistingDirectory(self, "选择安装目录", self.dir_edit.text())
            if path:
                self.dir_edit.setText(os.path.join(path, APP_NAME))

        def _install(self):
            target = self.dir_edit.text().strip()
            if not target:
                QMessageBox.warning(self, "提示", "请选择安装目录。")
                return
            self.install_btn.setEnabled(False)
            self.cancel_btn.setEnabled(False)
            self.progress.setVisible(True)
            self.status.setText("正在解压安装文件...")
            self.worker = InstallWorker(
                target, self.desktop_cb.isChecked(), self.startmenu_cb.isChecked()
            )
            self.worker.progress_signal.connect(self._on_progress)
            self.worker.done_signal.connect(self._on_done)
            self.worker.error_signal.connect(self._on_error)
            self.worker.start()

        def _on_progress(self, current, total):
            self.progress.setRange(0, total)
            self.progress.setValue(current)

        def _on_done(self, exe):
            self.installed_exe = exe
            self.status.setText(f"✅ 安装完成：{os.path.dirname(exe)}")
            self.run_btn.setVisible(True)
            self.install_btn.setVisible(False)
            self.cancel_btn.setText("完成")
            self.cancel_btn.setEnabled(True)

        def _on_error(self, message):
            self.status.setText("安装失败。")
            self.install_btn.setEnabled(True)
            self.cancel_btn.setEnabled(True)
            QMessageBox.critical(self, "安装失败", message)

        def _run_and_close(self):
            if self.installed_exe:
                subprocess.Popen([self.installed_exe], cwd=os.path.dirname(self.installed_exe))
            self.close()

    app = QApplication(sys.argv)
    app.setStyleSheet(
        """
        QWidget { background-color: #1A1613; color: #D9D0C7; font-size: 13px;
                  font-family: "Microsoft YaHei UI", sans-serif; }
        QLineEdit { background-color: #1F1A15; border: 1px solid #3A3129;
                    border-radius: 9px; padding: 8px 10px; color: #F1EAE2; }
        QLineEdit:focus { border: 1px solid #ED854A; }
        QPushButton { background-color: #2A231D; border: 1px solid #3E342B;
                      border-radius: 9px; padding: 8px 18px; color: #D9D0C7; }
        QPushButton:hover { background-color: #342B22; color: #FFFFFF; }
        QPushButton#PrimaryBtn {
            background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #C96A35, stop:1 #ED854A);
            border: 1px solid #F0A373; color: #FFFFFF; font-weight: bold; }
        QCheckBox { color: #D9D0C7; spacing: 6px; }
        QProgressBar { background-color: #1F1A15; border: 1px solid #3A3129;
                       border-radius: 9px; height: 16px; text-align: center; }
        QProgressBar::chunk {
            background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #C96A35, stop:1 #ED854A);
            border-radius: 8px; }
        """
    )
    window = SetupWindow()
    window.show()
    sys.exit(app.exec())


def main():
    args = [a for a in sys.argv[1:]]
    if "--silent" in args:
        paths = [a for a in args if not a.startswith("--")]
        target = paths[0] if paths else default_install_dir()
        exe = perform_install(target)
        print(f"INSTALLED {exe}")
        return
    run_gui()


if __name__ == "__main__":
    main()
