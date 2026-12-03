# -*- coding: utf-8 -*-
"""槿篱存档 - 界面层"""

import base64
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QProxyStyle,
    QPushButton,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)

import core
from core import (
    APP_NAME,
    CURRENT_VERSION,
    CHECK_ICON_FILE,
    CONFIG_FILE,
    DATA_DIR,
    DARK_QSS_FILE,
    LIGHT_QSS_FILE,
    MANIFEST_FILE,
    REPLACE_BACKUP_DIR,
    SAVE_DIR,
    WEBDAV_CONFIG_FILE,
    MiniWebDAV,
    WebDAVUploadWorker,
    DownloadManifestWorker,
    Yun139Client,
    detect_save_paths,
    detect_steamid_in_folder,
    get_current_steam_user,
    normalize_game_save_dir,
    patch_steamid_in_bytes,
    safe_extract_zip,
    scan_installed_steam_games,
)

ASSETS_DIR = os.path.join(core.get_bundle_dir(), "assets")
LOGO_SVG = os.path.join(ASSETS_DIR, "logo.svg")


def _dbg(msg):
    """轻量调试日志，便于定位打包环境问题。"""
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(os.path.join(DATA_DIR, "jinli_debug.log"), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 资源与主题
# ---------------------------------------------------------------------------

def get_logo_pixmap(size):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    if os.path.isfile(LOGO_SVG):
        renderer = QSvgRenderer(LOGO_SVG)
        if renderer.isValid():
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            renderer.render(painter)
            painter.end()
            return pixmap

    # 兜底：渐变圆角方块 + “槿”
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QColor("#C96A35"))
    gradient.setColorAt(1.0, QColor("#ED854A"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.2, size * 0.2)
    painter.fillPath(path, gradient)
    painter.setPen(QColor("#FFFFFF"))
    font = QFont("Microsoft YaHei UI", max(8, int(size * 0.5)), QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "槿")
    painter.end()
    return pixmap


def get_app_icon():
    return QIcon(get_logo_pixmap(256))


def load_theme_qss(theme_name="dark"):
    target_file = LIGHT_QSS_FILE if theme_name == "light" else DARK_QSS_FILE
    if not os.path.isfile(target_file):
        return ""
    try:
        raw_qss = Path(target_file).read_text(encoding="utf-8", errors="ignore")
        return raw_qss.replace("{{CHECK_ICON_PATH}}", CHECK_ICON_FILE.replace("\\", "/"))
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# 通用控件
# ---------------------------------------------------------------------------

class NoFocusProxyStyle(QProxyStyle):
    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect:
            return
        super().drawPrimitive(element, option, painter, widget)


class ArrowTransferButton(QPushButton):
    """自绘大箭头按钮：保存（向右）/ 替换（向左）。"""

    def __init__(self, main_text, sub_text="", direction="right", parent=None):
        super().__init__(parent)
        self.main_text = main_text
        self.sub_text = sub_text
        self.direction = direction
        self.setFixedSize(184, 78)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("background: transparent; border: none;")

    def _build_arrow_path(self, rect):
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        tip_len = 28.0
        wing_inset = 11.0
        path = QPainterPath()
        if self.direction == "right":
            shaft_right = x + w - tip_len
            path.moveTo(x + 6, y + wing_inset)
            path.lineTo(shaft_right, y + wing_inset)
            path.lineTo(shaft_right, y)
            path.lineTo(x + w, y + h / 2.0)
            path.lineTo(shaft_right, y + h)
            path.lineTo(shaft_right, y + h - wing_inset)
            path.lineTo(x + 6, y + h - wing_inset)
            path.quadTo(x, y + h - wing_inset, x, y + h - wing_inset - 6)
            path.lineTo(x, y + wing_inset + 6)
            path.quadTo(x, y + wing_inset, x + 6, y + wing_inset)
            path.closeSubpath()
            return path
        shaft_left = x + tip_len
        path.moveTo(x + w - 6, y + wing_inset)
        path.lineTo(shaft_left, y + wing_inset)
        path.lineTo(shaft_left, y)
        path.lineTo(x, y + h / 2.0)
        path.lineTo(shaft_left, y + h)
        path.lineTo(shaft_left, y + h - wing_inset)
        path.lineTo(x + w - 6, y + h - wing_inset)
        path.quadTo(x + w, y + h - wing_inset, x + w, y + h - wing_inset - 6)
        path.lineTo(x + w, y + wing_inset + 6)
        path.quadTo(x + w, y + wing_inset, x + w - 6, y + wing_inset)
        path.closeSubpath()
        return path

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        is_hover = self.underMouse()
        is_pressed = self.isDown()
        offset_y = 1.5 if is_pressed else 0.0
        draw_rect = QRectF(2.0, 2.0 + offset_y, self.width() - 4.0, self.height() - 4.0)
        arrow_path = self._build_arrow_path(draw_rect)
        grad = QLinearGradient(draw_rect.topLeft(), draw_rect.topRight())

        if self.direction == "right":
            if is_hover:
                grad.setColorAt(0.0, QColor("#D97A41"))
                grad.setColorAt(1.0, QColor("#F59A63"))
                border_col = QColor("#F8BC95")
            else:
                grad.setColorAt(0.0, QColor("#C96A35"))
                grad.setColorAt(1.0, QColor("#E07B40"))
                border_col = QColor("#F0A373")
        elif is_hover:
            grad.setColorAt(0.0, QColor("#8BAE49"))
            grad.setColorAt(1.0, QColor("#A7C957"))
            border_col = QColor("#D3E6A0")
        else:
            grad.setColorAt(0.0, QColor("#7A9A3E"))
            grad.setColorAt(1.0, QColor("#93B448"))
            border_col = QColor("#BCD77C")

        painter.fillPath(arrow_path, grad)
        pen = QPen(border_col, 1.8 if is_hover else 1.2)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(arrow_path)

        cy = draw_rect.center().y()
        chev_pen = QPen(QColor(255, 255, 255, 230 if is_hover else 190), 2.4)
        chev_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        chev_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(chev_pen)
        if self.direction == "right":
            for dx in (0, -8):
                cx = draw_rect.right() - 14 + dx
                chev = QPainterPath()
                chev.moveTo(cx - 5, cy - 6)
                chev.lineTo(cx + 1, cy)
                chev.lineTo(cx - 5, cy + 6)
                painter.drawPath(chev)
            text_rect = QRectF(
                draw_rect.left() + 8,
                draw_rect.top() + 11,
                draw_rect.width() - 36,
                draw_rect.height() - 22,
            )
        else:
            for dx in (0, 8):
                cx = draw_rect.left() + 14 + dx
                chev = QPainterPath()
                chev.moveTo(cx + 5, cy - 6)
                chev.lineTo(cx - 1, cy)
                chev.lineTo(cx + 5, cy + 6)
                painter.drawPath(chev)
            text_rect = QRectF(
                draw_rect.left() + 28,
                draw_rect.top() + 11,
                draw_rect.width() - 36,
                draw_rect.height() - 22,
            )

        painter.setPen(QColor("#FFFFFF"))
        painter.setFont(QFont("Microsoft YaHei UI", 11, QFont.Weight.Bold))
        if self.sub_text:
            top_half = QRectF(
                text_rect.left(),
                text_rect.top() + 2,
                text_rect.width(),
                text_rect.height() * 0.55,
            )
            bot_half = QRectF(
                text_rect.left(),
                text_rect.top() + text_rect.height() * 0.5,
                text_rect.width(),
                text_rect.height() * 0.45,
            )
            painter.drawText(top_half, Qt.AlignmentFlag.AlignCenter, self.main_text)
            painter.setFont(QFont("Microsoft YaHei UI", 8, QFont.Weight.DemiBold))
            painter.setPen(QColor(255, 255, 255, 215))
            painter.drawText(bot_half, Qt.AlignmentFlag.AlignCenter, self.sub_text)
        else:
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self.main_text)
        painter.end()


class CheckableListWidget(QListWidget):
    def __init__(self, single_check=True, parent=None):
        super().__init__(parent)
        self.single_check = single_check
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSpacing(2)
        self.itemClicked.connect(self._on_item_clicked)

    def add_check_item(self, display_text, raw_value=None, checked=False, selectable=True):
        item = QListWidgetItem(display_text)
        item.setData(Qt.ItemDataRole.UserRole, raw_value)
        if selectable:
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setCheckState(
                Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            )
        else:
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.addItem(item)
        return item

    def _on_item_clicked(self, item):
        # 无勾选框的提示行不参与切换
        if not (item.flags() & Qt.ItemFlag.ItemIsSelectable):
            return
        state = item.checkState()
        new_state = (
            Qt.CheckState.Unchecked if state == Qt.CheckState.Checked else Qt.CheckState.Checked
        )
        if self.single_check and new_state == Qt.CheckState.Checked:
            for index in range(self.count()):
                other = self.item(index)
                if other is not item and (other.flags() & Qt.ItemFlag.ItemIsSelectable):
                    other.setCheckState(Qt.CheckState.Unchecked)
        item.setCheckState(new_state)

    def get_checked_values(self):
        values = []
        for index in range(self.count()):
            item = self.item(index)
            if not (item.flags() & Qt.ItemFlag.ItemIsSelectable):
                continue
            if item.checkState() == Qt.CheckState.Checked:
                values.append(item.data(Qt.ItemDataRole.UserRole))
        return values

    def get_first_checked_value(self):
        values = self.get_checked_values()
        return values[0] if values else None


# ---------------------------------------------------------------------------
# 对话框
# ---------------------------------------------------------------------------

class SaveNameInputDialog(QDialog):
    def __init__(self, title_text, default_name, is_cloud=False, game_name="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title_text)
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setMinimumWidth(460)
        self.default_name = default_name
        self.is_cloud = is_cloud
        self.game_name = game_name
        self.time_suffix = datetime.now().strftime("%Y%m%d_%H%M%S")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        icon_str = "☁️" if is_cloud else "💾"
        header = QLabel(f"{icon_str} {title_text}")
        header.setObjectName("CardTitle")
        layout.addWidget(header)

        tip = QLabel("可直接点击确认使用默认名称，或输入自定义备注名（系统将自动追加时间戳）：")
        tip.setObjectName("SubSectionTitle")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        self.name_edit = QLineEdit()
        self.name_edit.setText(default_name)
        self.name_edit.setPlaceholderText(f"默认名称: {default_name}")
        self.name_edit.selectAll()
        self.name_edit.textChanged.connect(self._update_preview)
        layout.addWidget(self.name_edit)

        self.preview_lbl = QLabel()
        self.preview_lbl.setObjectName("MutedPathLabel")
        self.preview_lbl.setWordWrap(True)
        layout.addWidget(self.preview_lbl)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("✔ 确认保存")
        ok_btn.setObjectName("CloudBtn" if is_cloud else "PrimaryBtn")
        ok_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self.accept)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(ok_btn)
        layout.addLayout(buttons)
        self._update_preview()

    def _get_clean_base_name(self):
        raw = self.name_edit.text().strip() or self.default_name
        return re.sub(r'[\\/:*?"<>|]+', "_", raw)

    def _update_preview(self):
        base = self._get_clean_base_name()
        if self.is_cloud:
            safe_game = re.sub(r'[\\/:*?"<>|]+', "_", self.game_name or "Game")
            self.preview_lbl.setText(
                f"📦 云端将保存为：{safe_game}_{base}_{self.time_suffix}.zip"
            )
        else:
            self.preview_lbl.setText(f"📂 存档库将保存为：{base}_{self.time_suffix}")

    def get_custom_base_name(self):
        return self._get_clean_base_name()

    def get_final_local_folder_name(self):
        return f"{self._get_clean_base_name()}_{self.time_suffix}"


class CloudUploadProgressDialog(QDialog):
    def __init__(self, game_name, save_label, parent=None):
        super().__init__(parent)
        self.setWindowTitle("正在备份存档至云端...")
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
        )
        self.setModal(True)
        self.setFixedSize(460, 175)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        title = QLabel(f"☁️ 正在上传【{game_name}】存档 ({save_label})")
        title.setObjectName("CardTitle")
        layout.addWidget(title)
        self.status_lbl = QLabel("准备打包本地存档文件...")
        self.status_lbl.setObjectName("SubSectionTitle")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

    def update_progress(self, percent, status_text):
        self.progress_bar.setValue(percent)
        self.status_lbl.setText(status_text)


class SwitchGameDialog(QDialog):
    def __init__(self, games_dict, current_game, parent=None):
        super().__init__(parent)
        self.setWindowTitle("游戏库管理 · 切换与删除")
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setMinimumSize(560, 420)
        self.games = dict(games_dict)
        self.selected_game = current_game
        self.modified = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)
        header = QHBoxLayout()
        title = QLabel("🎮 已配置的游戏列表")
        title.setObjectName("CardTitle")
        header.addWidget(title)
        header.addStretch(1)
        tip = QLabel("提示：点击勾选框或整行均可直接勾选")
        tip.setObjectName("SubSectionTitle")
        header.addWidget(tip)
        layout.addLayout(header)

        self.game_list = CheckableListWidget(single_check=True)
        layout.addWidget(self.game_list, 1)

        buttons = QHBoxLayout()
        self.btn_delete = QPushButton("🗑️ 删除选中游戏")
        self.btn_delete.setObjectName("DangerBtn")
        self.btn_delete.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_delete.clicked.connect(self._delete_checked_game)
        buttons.addWidget(self.btn_delete)
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel_btn.clicked.connect(self.reject)
        self.btn_switch = QPushButton("⚡ 切换到选中游戏")
        self.btn_switch.setObjectName("PrimaryBtn")
        self.btn_switch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_switch.clicked.connect(self._confirm_switch)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(self.btn_switch)
        layout.addLayout(buttons)
        self._populate_games()

    def _populate_games(self):
        self.game_list.clear()
        if not self.games:
            self.game_list.add_check_item(
                "（当前暂无已添加的游戏，请先在主界面点击【+ 添加新游戏】）",
                selectable=False,
            )
            self.btn_delete.setEnabled(False)
            self.btn_switch.setEnabled(False)
            return
        self.btn_delete.setEnabled(True)
        self.btn_switch.setEnabled(True)
        for game_name, game_path in self.games.items():
            is_current = game_name == self.selected_game
            badge = "  [当前使用]" if is_current else ""
            display = f"🎯 {game_name}{badge}\n     📂 路径: {game_path}"
            self.game_list.add_check_item(display, raw_value=game_name, checked=is_current)

    def _delete_checked_game(self):
        target = self.game_list.get_first_checked_value()
        if not target:
            QMessageBox.warning(self, "提示", "请先在列表中勾选要删除的游戏！")
            return
        reply = QMessageBox.question(
            self,
            "删除游戏确认",
            f"确定要从配置列表中移除游戏【{target}】吗？\n"
            "（注：仅移除软件配置记录，不会删除电脑上的本地存档文件）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.games.pop(target, None)
            self.modified = True
            if self.selected_game == target:
                self.selected_game = next(iter(self.games.keys()), "")
            self._populate_games()

    def _confirm_switch(self):
        target = self.game_list.get_first_checked_value()
        if not target and self.games:
            QMessageBox.warning(self, "提示", "请先勾选需要切换的目标游戏！")
            return
        self.selected_game = target or ""
        self.accept()


class LocalSteamGamesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("识别本机 Steam 游戏")
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setMinimumSize(600, 460)
        self.all_games = scan_installed_steam_games()
        self.selected_game_info = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        title = QLabel("🖥️ 本机已安装的 Steam 游戏")
        title.setObjectName("CardTitle")
        header.addWidget(title)
        self.count_badge = QLabel(f"共扫描到 {len(self.all_games)} 款游戏")
        self.count_badge.setObjectName("CountBadge")
        header.addWidget(self.count_badge)
        header.addStretch(1)
        layout.addLayout(header)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 输入游戏名称或 AppID 快速筛选...")
        self.search_edit.textChanged.connect(self._filter_list)
        layout.addWidget(self.search_edit)

        self.game_list = CheckableListWidget(single_check=True)
        layout.addWidget(self.game_list, 1)

        buttons = QHBoxLayout()
        rescan_btn = QPushButton("🔄 重新扫描")
        rescan_btn.setObjectName("ToolBtn")
        rescan_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        rescan_btn.clicked.connect(self._rescan)
        buttons.addWidget(rescan_btn)
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("✔ 添加选中游戏")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ok_btn.clicked.connect(self._confirm_select)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(ok_btn)
        layout.addLayout(buttons)
        self._populate_list(self.all_games)

    def _rescan(self):
        self.all_games = scan_installed_steam_games()
        self.count_badge.setText(f"共扫描到 {len(self.all_games)} 款游戏")
        self._filter_list(self.search_edit.text())

    def _filter_list(self, keyword):
        kw = keyword.strip().lower()
        if not kw:
            filtered = self.all_games
        else:
            filtered = [
                game
                for game in self.all_games
                if kw in game["name"].lower() or kw in game["appid"].lower()
            ]
        self._populate_list(filtered)

    def _populate_list(self, games):
        self.game_list.clear()
        if not games:
            self.game_list.add_check_item(
                "（未找到匹配的本地 Steam 游戏，请确认本机已安装 Steam 游戏）",
                selectable=False,
            )
            return
        for index, game in enumerate(games):
            install_path = game.get("install_path") or game["library"]
            display = (
                f"🎮  {game['name']}      [AppID: {game['appid']}]\n"
                f"     📂 安装路径: {install_path}"
            )
            self.game_list.add_check_item(display, raw_value=game, checked=index == 0)

    def _confirm_select(self):
        chosen = self.game_list.get_first_checked_value()
        if not chosen or not isinstance(chosen, dict):
            QMessageBox.warning(self, "提示", "请先在列表中勾选一款游戏！")
            return
        self.selected_game_info = chosen
        self.accept()


class AddGameDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("添加新游戏 · 智能路径识别")
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setMinimumWidth(580)
        self.selected_install_path = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(16)
        header = QHBoxLayout()
        title = QLabel("➕ 添加游戏配置")
        title.setObjectName("CardTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.scan_local_btn = QPushButton("🖥️ 识别本机游戏")
        self.scan_local_btn.setObjectName("CloudBtn")
        self.scan_local_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scan_local_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scan_local_btn.clicked.connect(self._open_local_steam_games_dialog)
        header.addWidget(self.scan_local_btn)
        layout.addLayout(header)

        form = QFormLayout()
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(
            "例如：Phantom Blade Zero / 底特律：变人 (可留空自动填充)"
        )
        self.appid_edit = QLineEdit()
        self.appid_edit.setPlaceholderText(
            "可选：输入 Steam AppID 精确识别 (如: 4115450 / 1222140)"
        )
        path_box = QHBoxLayout()
        path_box.setSpacing(8)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("游戏本地存档主目录路径...")
        self.auto_btn = QPushButton("🔍 自动探测")
        self.auto_btn.setObjectName("CloudBtn")
        self.auto_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.auto_btn.clicked.connect(lambda: self._auto_detect(silent_if_no_manifest=False))
        self.manual_btn = QPushButton("浏览...")
        self.manual_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.manual_btn.clicked.connect(self._manual_browse)
        path_box.addWidget(self.path_edit, 1)
        path_box.addWidget(self.auto_btn)
        path_box.addWidget(self.manual_btn)
        form.addRow("游戏名称:", self.name_edit)
        form.addRow("Steam AppID:", self.appid_edit)
        form.addRow("存档主目录:", path_box)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("✔ 确认添加")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ok_btn.clicked.connect(self.accept)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(ok_btn)
        layout.addLayout(buttons)

    def _open_local_steam_games_dialog(self):
        dlg = LocalSteamGamesDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_game_info:
            info = dlg.selected_game_info
            self.name_edit.setText(info["name"])
            self.appid_edit.setText(info["appid"])
            self.selected_install_path = info.get("install_path", "")
            if os.path.exists(MANIFEST_FILE):
                self._auto_detect(silent_if_no_manifest=True)

    def _manual_browse(self):
        path = QFileDialog.getExistingDirectory(
            self, "选择游戏存档主目录", os.path.expanduser("~")
        )
        if path:
            normalized, adjust_msg = normalize_game_save_dir(path)
            self.path_edit.setText(normalized)
            if adjust_msg:
                QMessageBox.information(self, "路径已智能优化", adjust_msg)

    def _auto_detect(self, silent_if_no_manifest=False):
        appid = self.appid_edit.text().strip()
        game_name = self.name_edit.text().strip()
        if not appid and not game_name:
            if not silent_if_no_manifest:
                QMessageBox.warning(self, "提示", "请先输入游戏名称或 Steam AppID！")
            return
        if not os.path.exists(MANIFEST_FILE):
            if not silent_if_no_manifest:
                QMessageBox.warning(
                    self,
                    "缺少数据库",
                    "尚未下载 manifest.yaml，请先前往【数据库与云同步】页面点击更新数据库！",
                )
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            candidates, detected_name, note = detect_save_paths(
                game_name=game_name,
                appid=appid,
                install_path=self.selected_install_path,
                hint_path=self.path_edit.text().strip(),
            )
        finally:
            QApplication.restoreOverrideCursor()

        if not candidates:
            if not silent_if_no_manifest:
                QMessageBox.warning(self, "未匹配到路径", f"{note}\n\n请手动浏览选择。")
            return

        chosen = candidates[0]["path"]
        if len(candidates) > 1:
            items = [item["path"] for item in candidates]
            chosen, ok = QInputDialog.getItem(
                self, "选择存档目录", "检测到多个候选路径，请选择：", items, 0, False
            )
            if not ok:
                return

        final_path, adjust_msg = normalize_game_save_dir(chosen)
        self.path_edit.setText(final_path)
        if not self.name_edit.text().strip() and detected_name:
            self.name_edit.setText(detected_name)

        info_text = f"成功定位存档主目录：\n{final_path}"
        if note:
            info_text += f"\n\n{note}"
        if adjust_msg:
            info_text += f"\n\n{adjust_msg}"
        QMessageBox.information(self, "识别成功", info_text)

    def get_data(self):
        raw_path = self.path_edit.text().strip()
        normalized, _ = normalize_game_save_dir(raw_path)
        return self.name_edit.text().strip(), normalized


def _normalize_yun139_auth(value):
    raw = (value or "").strip()
    if raw.lower().startswith("basic "):
        raw = raw[6:].strip()
    if len(raw) < 20:
        return None
    raw = raw.replace("-", "+").replace("_", "/")
    try:
        decoded = base64.b64decode(raw + "=" * (-len(raw) % 4)).decode(
            "utf-8", "ignore"
        )
    except Exception:
        return None
    parts = decoded.split(":")
    if len(parts) >= 3 and parts[1]:
        return raw
    return None


AUTH_CAPTURE_JS = r"""
(function () {
  try {
    var store = function (value) {
      if (!value) return;
      value = String(value).trim();
      if (value.toLowerCase().indexOf('basic ') === 0) value = value.substring(6).trim();
      if (value.length < 20) return;
      window.__jinliAuth = value;
      try { localStorage.setItem('__jinli_captured_auth', value); } catch (e) {}
    };
    var trusted = function (url) {
      return !url || String(url).indexOf('139.com') >= 0;
    };
    var originalOpen = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url) {
      try { this.__jinliUrl = String(url || ''); } catch (e) {}
      return originalOpen.apply(this, arguments);
    };
    var originalSet = XMLHttpRequest.prototype.setRequestHeader;
    XMLHttpRequest.prototype.setRequestHeader = function (key, value) {
      try {
        if (String(key).toLowerCase() === 'authorization' && trusted(this.__jinliUrl)) {
          store(value);
        }
      } catch (e) {}
      return originalSet.apply(this, arguments);
    };
    var originalFetch = window.fetch;
    if (originalFetch) {
      window.fetch = function (input, init) {
        try {
          var url = (typeof input === 'string') ? input : ((input && input.url) || '');
          var headers = (init && init.headers) || (input && input.headers);
          if (headers && trusted(url)) {
            if (typeof headers.get === 'function') {
              var auth = headers.get('Authorization');
              if (auth) store(auth);
            } else if (Array.isArray(headers)) {
              for (var i = 0; i < headers.length; i++) {
                if (String(headers[i][0]).toLowerCase() === 'authorization') store(headers[i][1]);
              }
            } else {
              for (var key in headers) {
                if (String(key).toLowerCase() === 'authorization') store(headers[key]);
              }
            }
          }
        } catch (e) {}
        return originalFetch.apply(this, arguments);
      };
    }
  } catch (e) {}
})();
"""


class Yun139VerifyWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, token, root_folder):
        super().__init__()
        self.token = token
        self.root_folder = root_folder

    def run(self):
        try:
            client = Yun139Client(self.token, self.root_folder)
            client.test_connection()
            self.done.emit(True, client.authorization)
        except Exception as exc:
            self.done.emit(False, str(exc))


class Yun139LoginDialog(QDialog):
    """内嵌移动云盘登录页，登录后自动抓取请求头中的 Authorization。"""

    def __init__(self, parent=None, root_folder="GameSaveManager"):
        super().__init__(parent)
        self.token = ""
        self._verifying = False
        self.root_folder = root_folder or "GameSaveManager"
        self.setWindowTitle("登录移动云盘 · 自动抓取令牌")
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.resize(980, 700)
        _dbg("Yun139LoginDialog: __init__ start")

        from PySide6.QtWebEngineCore import (
            QWebEnginePage,
            QWebEngineProfile,
            QWebEngineScript,
        )
        from PySide6.QtWebEngineWidgets import QWebEngineView

        _dbg("Yun139LoginDialog: webengine imported")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        tip = QLabel(
            "请在下方窗口登录移动云盘。登录成功后，软件会自动抓取请求头中的 "
            "Authorization 令牌并验证；也可以点击【从剪贴板读取】手动补充。"
        )
        tip.setObjectName("SubSectionTitle")
        tip.setWordWrap(True)
        layout.addWidget(tip)

        storage_dir = os.path.join(DATA_DIR, "webengine")
        os.makedirs(storage_dir, exist_ok=True)
        self.profile = QWebEngineProfile("jinli-yun139", self)
        self.profile.setPersistentStoragePath(storage_dir)
        self.profile.setCachePath(os.path.join(storage_dir, "cache"))
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        self.profile.setHttpUserAgent(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        self.page = QWebEnginePage(self.profile, self)
        self.view = QWebEngineView(self)
        self.view.setPage(self.page)
        layout.addWidget(self.view, 1)
        _dbg("Yun139LoginDialog: view created")

        script = QWebEngineScript()
        script.setName("jinli_yun139_auth_hook")
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(True)
        script.setSourceCode(AUTH_CAPTURE_JS)
        self.page.scripts().insert(script)

        bottom = QHBoxLayout()
        self.status_lbl = QLabel("等待登录并抓取令牌...")
        self.status_lbl.setObjectName("SubSectionTitle")
        self.status_lbl.setWordWrap(True)
        bottom.addWidget(self.status_lbl, 1)
        clipboard_btn = QPushButton("📋 从剪贴板读取")
        clipboard_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        clipboard_btn.clicked.connect(self._use_clipboard)
        bottom.addWidget(clipboard_btn)
        cancel_btn = QPushButton("取消")
        cancel_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cancel_btn.clicked.connect(self.reject)
        bottom.addWidget(cancel_btn)
        layout.addLayout(bottom)

        self.page.loadFinished.connect(self._on_load_finished)
        self.view.setUrl(QUrl("https://yun.139.com/"))
        _dbg("Yun139LoginDialog: loadUrl called")
        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(700)
        self.poll_timer.timeout.connect(self._poll_auth)
        self.poll_timer.start()

    def _on_load_finished(self, ok):
        try:
            _dbg(
                f"loadFinished ok={ok} url={self.page.url().toString()} "
                f"title={self.page.title()!r}"
            )
        except Exception:
            pass
        if ok:
            self.page.runJavaScript(
                "try { localStorage.removeItem('__jinli_captured_auth'); } catch (e) {}"
            )

    def _poll_auth(self):
        if self._verifying or not self.isVisible():
            return
        self.page.runJavaScript(
            "window.__jinliAuth || localStorage.getItem('__jinli_captured_auth') || ''",
            self._on_auth_value,
        )

    def _on_auth_value(self, value):
        token = _normalize_yun139_auth(value)
        if token and not self._verifying:
            _dbg("Yun139LoginDialog: captured auth token, verifying")
            self._start_verify(token)

    def _use_clipboard(self):
        token = _normalize_yun139_auth(QApplication.clipboard().text())
        if not token:
            QMessageBox.warning(
                self,
                "剪贴板中没有有效令牌",
                "请复制 Authorization: Basic 后面的完整字符串后再试。",
            )
            return
        self._start_verify(token)

    def _start_verify(self, token):
        if self._verifying:
            return
        self._verifying = True
        self.status_lbl.setText("已抓取到令牌，正在验证云端权限...")
        self.verify_worker = Yun139VerifyWorker(token, self.root_folder)
        self.verify_worker.done.connect(self._on_verified)
        self.verify_worker.start()

    def _on_verified(self, ok, payload):
        if ok:
            _dbg("Yun139LoginDialog: verify OK")
            self.token = payload
            self.poll_timer.stop()
            self.accept()
            return
        _dbg("Yun139LoginDialog: verify failed: " + str(payload))
        self._verifying = False
        reason = str(payload or "").strip()[:120]
        self.status_lbl.setText(
            f"抓取到的令牌暂不可用（{reason}）。请确认已登录成功；"
            "也可以点击【从剪贴板读取】补充。"
        )

    def closeEvent(self, event):
        self.poll_timer.stop()
        super().closeEvent(event)


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------

class FullScanWorker(QThread):
    progress_signal = Signal(int, int, int)
    finished_signal = Signal(list)

    def __init__(self, roots, parent=None):
        super().__init__(parent)
        self.roots = roots
        self._stopped = False

    def stop(self):
        self._stopped = True

    def run(self):
        try:
            result = core.scan_save_games(
                extra_roots=self.roots,
                progress=lambda a, b, c: self.progress_signal.emit(a, b, c),
                should_stop=lambda: self._stopped,
            )
        except Exception:
            result = []
        self.finished_signal.emit(result)


class FullScanDialog(QDialog):
    """全盘扫描游戏存档（含非 Steam 游戏），并批量导入。"""

    def __init__(self, roots=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("🗂️ 全盘扫描游戏存档")
        self.resize(820, 640)
        self.roots = list(roots or [])
        self.selected = []
        self.worker = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.setSpacing(12)

        info = QLabel(
            "自动扫描 Steam 库与系统标准存档位置（AppData / Documents / Saved Games 等），\n"
            "不依赖 Steam 也能发现其他单机游戏。若还有独立游戏安装目录（如 D:\\Games），\n"
            "可添加到下方列表，扫描时会检查其直接子目录。"
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        roots_row = QHBoxLayout()
        self.roots_list = QListWidget()
        self.roots_list.setFixedHeight(84)
        roots_row.addWidget(self.roots_list, 1)
        roots_btns = QVBoxLayout()
        add_root_btn = QPushButton("➕ 添加目录")
        add_root_btn.clicked.connect(self._add_root)
        remove_root_btn = QPushButton("➖ 移除选中")
        remove_root_btn.clicked.connect(self._remove_root)
        roots_btns.addWidget(add_root_btn)
        roots_btns.addWidget(remove_root_btn)
        roots_row.addLayout(roots_btns)
        layout.addLayout(roots_row)
        self._reload_roots()

        scan_row = QHBoxLayout()
        self.start_btn = QPushButton("🔍 开始扫描")
        self.start_btn.setObjectName("PrimaryBtn")
        self.start_btn.clicked.connect(self._start_scan)
        scan_row.addWidget(self.start_btn)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        scan_row.addWidget(self.progress, 1)
        layout.addLayout(scan_row)

        self.status_lbl = QLabel("点击【开始扫描】，通常几秒内完成。")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        self.results = CheckableListWidget(single_check=False)
        layout.addWidget(self.results, 1)

        bottom = QHBoxLayout()
        select_all_btn = QPushButton("全选")
        select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        select_none_btn = QPushButton("全不选")
        select_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        bottom.addWidget(select_all_btn)
        bottom.addWidget(select_none_btn)
        bottom.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.reject)
        bottom.addWidget(close_btn)
        self.import_btn = QPushButton("📥 导入选中")
        self.import_btn.setObjectName("PrimaryBtn")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._import_selected)
        bottom.addWidget(self.import_btn)
        layout.addLayout(bottom)

    def _reload_roots(self):
        self.roots_list.clear()
        for root in self.roots:
            self.roots_list.addItem(root)

    def _add_root(self):
        path = QFileDialog.getExistingDirectory(
            self, "选择其他游戏安装库目录", os.path.expanduser("~")
        )
        if path:
            normalized = os.path.normpath(path)
            if normalized not in self.roots:
                self.roots.append(normalized)
                self._reload_roots()

    def _remove_root(self):
        row = self.roots_list.currentRow()
        if 0 <= row < len(self.roots):
            self.roots.pop(row)
            self._reload_roots()

    def _start_scan(self):
        if not os.path.exists(MANIFEST_FILE):
            QMessageBox.warning(
                self, "缺少数据库", "尚未下载 manifest.yaml，请先到【数据库与云同步】更新数据库。"
            )
            return
        self.start_btn.setEnabled(False)
        self.import_btn.setEnabled(False)
        self.results.clear()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status_lbl.setText("正在扫描，请稍候...")
        self.worker = FullScanWorker(self.roots, self)
        self.worker.progress_signal.connect(self._on_progress)
        self.worker.finished_signal.connect(self._on_finished)
        self.worker.start()

    def _on_progress(self, current, total, found):
        if total:
            self.progress.setRange(0, total)
            self.progress.setValue(current)
        self.status_lbl.setText(f"已扫描 {current}/{total} 个条目，发现 {found} 个游戏...")

    def _on_finished(self, result):
        count = 0
        for game in result:
            for path in game["paths"]:
                display = f"🎮 {game['name']}\n     📂 {path}"
                self.results.add_check_item(
                    display,
                    raw_value={"name": game["name"], "path": path},
                    checked=True,
                )
                count += 1
        self.progress.setValue(self.progress.maximum())
        self.start_btn.setEnabled(True)
        self.import_btn.setEnabled(count > 0)
        if count:
            self.status_lbl.setText(
                f"扫描完成：发现 {len(result)} 个游戏，共 {count} 个存档目录。"
                "勾选需要的项目后点击【导入选中】。"
            )
        else:
            self.status_lbl.setText(
                "扫描完成，未发现新的存档目录。可尝试添加其他游戏安装目录后重新扫描。"
            )

    def _set_all_checked(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for index in range(self.results.count()):
            item = self.results.item(index)
            if item.flags() & Qt.ItemFlag.ItemIsSelectable:
                item.setCheckState(state)

    def _import_selected(self):
        selected = []
        for index in range(self.results.count()):
            item = self.results.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                value = item.data(Qt.ItemDataRole.UserRole)
                if isinstance(value, dict):
                    selected.append(value)
        if not selected:
            QMessageBox.information(self, "提示", "请先勾选要导入的游戏存档目录。")
            return
        self.selected = selected
        self.accept()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.worker.wait(3000)
        super().closeEvent(event)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{CURRENT_VERSION}")
        self.setWindowIcon(get_app_icon())
        self.resize(1260, 770)
        self.setMinimumSize(1100, 700)

        self.games = {}
        self.scan_roots = []
        self.current_game = ""
        self.current_theme = "dark"
        self.archive_root = SAVE_DIR
        self.custom_backup_dir = ""

        self._init_layout()
        self.load_all_configs()
        self.apply_theme(self.current_theme, save_cfg=False)
        self.refresh_all_lists()
        self._clear_all_button_focus()

    def _clear_all_button_focus(self):
        for button in self.findChildren(QPushButton):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def apply_theme(self, theme_name, save_cfg=True):
        self.current_theme = "light" if theme_name == "light" else "dark"
        qss_content = load_theme_qss(self.current_theme)
        app = QApplication.instance()
        if app and qss_content:
            app.setStyleSheet(qss_content)
        self.btn_theme_dark.setChecked(self.current_theme == "dark")
        self.btn_theme_light.setChecked(self.current_theme == "light")
        if save_cfg:
            self.save_games_config()

    def _init_layout(self):
        main_hbox = QHBoxLayout(self)
        main_hbox.setContentsMargins(0, 0, 0, 0)
        main_hbox.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("SidebarFrame")
        sidebar.setFixedWidth(250)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(16, 18, 16, 16)
        side_layout.setSpacing(8)

        logo_row = QHBoxLayout()
        logo_row.setSpacing(8)
        logo_label = QLabel()
        logo_label.setPixmap(get_logo_pixmap(30))
        logo_label.setFixedSize(30, 30)
        logo_label.setStyleSheet("background: transparent;")
        logo_row.addWidget(logo_label)
        title_lbl = QLabel(APP_NAME)
        title_lbl.setObjectName("AppMainTitle")
        logo_row.addWidget(title_lbl)
        logo_row.addStretch(1)
        side_layout.addLayout(logo_row)

        self.version_lbl = QLabel(f"🌿 当前版本：v{CURRENT_VERSION}")
        self.version_lbl.setObjectName("VersionBadgeLatest")
        self.version_lbl.setWordWrap(True)
        side_layout.addWidget(self.version_lbl)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(6)
        self.theme_btn_group = QButtonGroup(self)
        self.btn_theme_dark = QPushButton("🌙 暖棕暗夜")
        self.btn_theme_dark.setObjectName("ThemeSwitchBtn")
        self.btn_theme_dark.setCheckable(True)
        self.btn_theme_dark.setChecked(True)
        self.btn_theme_dark.clicked.connect(lambda: self.apply_theme("dark"))
        self.btn_theme_light = QPushButton("☀️ 暖纸明亮")
        self.btn_theme_light.setObjectName("ThemeSwitchBtn")
        self.btn_theme_light.setCheckable(True)
        self.btn_theme_light.clicked.connect(lambda: self.apply_theme("light"))
        self.theme_btn_group.addButton(self.btn_theme_dark, 0)
        self.theme_btn_group.addButton(self.btn_theme_light, 1)
        theme_row.addWidget(self.btn_theme_dark)
        theme_row.addWidget(self.btn_theme_light)
        side_layout.addLayout(theme_row)

        nav_title = QLabel("功能导航")
        nav_title.setObjectName("SubSectionTitle")
        side_layout.addWidget(nav_title)

        self.nav_btn_group = QButtonGroup(self)
        self.btn_save_page = QPushButton("📁  存档管理中心")
        self.btn_save_page.setObjectName("NavBtn")
        self.btn_save_page.setCheckable(True)
        self.btn_save_page.setChecked(True)
        self.btn_config_page = QPushButton("☁️  数据库与云同步")
        self.btn_config_page.setObjectName("NavBtn")
        self.btn_config_page.setCheckable(True)
        self.nav_btn_group.addButton(self.btn_save_page, 0)
        self.nav_btn_group.addButton(self.btn_config_page, 1)
        self.nav_btn_group.idClicked.connect(self._switch_page)
        side_layout.addWidget(self.btn_save_page)
        side_layout.addWidget(self.btn_config_page)

        self.game_lib_ad_btn = QPushButton("🎮 槿篱游戏库\n免费下载游戏 · 点击前往 ↗")
        self.game_lib_ad_btn.setObjectName("GameLibAdBtn")
        self.game_lib_ad_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.game_lib_ad_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.game_lib_ad_btn.setToolTip("https://game.jinlizhijia.top/games")
        self.game_lib_ad_btn.setFixedHeight(64)
        self.game_lib_ad_btn.setStyleSheet(
            "QPushButton#GameLibAdBtn {"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
            " stop:0 #B85C2C, stop:1 #ED854A);"
            " color: #FFFFFF; border: 1px solid rgba(255,255,255,60);"
            " border-radius: 9px; padding: 8px 10px;"
            " font-size: 13px; font-weight: bold; text-align: left; }"
            "QPushButton#GameLibAdBtn:hover {"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
            " stop:0 #C96A35, stop:1 #F59A63);"
            " border: 1px solid rgba(255,255,255,140); }"
            "QPushButton#GameLibAdBtn:pressed {"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
            " stop:0 #A5502A, stop:1 #D97A41); }"
        )
        self.game_lib_ad_btn.clicked.connect(self.open_game_library)
        side_layout.addWidget(self.game_lib_ad_btn)

        # GitHub 仓库入口
        self.github_repo_btn = QPushButton("⭐ GitHub 仓库\n开源地址 · 点击访问 ↗")
        self.github_repo_btn.setObjectName("GitHubRepoBtn")
        self.github_repo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.github_repo_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.github_repo_btn.setToolTip("https://github.com/jinli66772/jinli-save")
        self.github_repo_btn.setFixedHeight(52)
        self.github_repo_btn.setStyleSheet(
            "QPushButton#GitHubRepoBtn {"
            " background-color: transparent;"
            " color: #8D8073; border: 1px dashed #5A4A3B;"
            " border-radius: 9px; padding: 6px 10px;"
            " font-size: 12px; font-weight: 600; text-align: left; }"
            "QPushButton#GitHubRepoBtn:hover {"
            " background-color: #241E19; color: #ED854A;"
            " border: 1px dashed #ED854A; }"
        )
        self.github_repo_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl("https://github.com/jinli66772/jinli-save")
            )
        )
        side_layout.addWidget(self.github_repo_btn)
        side_layout.addStretch(1)

        footer = QLabel("🌿 本地优先 · 云备份可选")
        footer.setObjectName("SubSectionTitle")
        footer.setWordWrap(True)
        side_layout.addWidget(footer)

        main_hbox.addWidget(sidebar)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_save_manager_page())
        self.stack.addWidget(self._build_cloud_config_page())
        main_hbox.addWidget(self.stack, 1)

    def _switch_page(self, index):
        self.stack.setCurrentIndex(index)

    def open_game_library(self):
        QDesktopServices.openUrl(QUrl("https://game.jinlizhijia.top/games"))

    def _build_save_manager_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        top_card = QFrame()
        top_card.setObjectName("TopBarCard")
        top_vbox = QVBoxLayout(top_card)
        top_vbox.setContentsMargins(18, 14, 18, 14)
        top_vbox.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        lbl_current = QLabel("🎯 当前激活游戏:")
        lbl_current.setObjectName("CardTitle")
        row1.addWidget(lbl_current)
        self.current_game_lbl = QLabel("未选择游戏")
        self.current_game_lbl.setObjectName("GameBadge")
        row1.addWidget(self.current_game_lbl)
        row1.addStretch(1)
        self.switch_game_btn = QPushButton("🔁 切换 / 管理游戏")
        self.switch_game_btn.clicked.connect(self.switch_game_dialog)
        self.full_scan_btn = QPushButton("🗂️ 全盘扫描存档")
        self.full_scan_btn.setObjectName("ToolBtn")
        self.full_scan_btn.clicked.connect(self.open_full_scan_dialog)
        self.add_game_btn = QPushButton("➕ 添加新游戏")
        self.add_game_btn.setObjectName("PrimaryBtn")
        self.add_game_btn.clicked.connect(self.add_game_dialog)
        row1.addWidget(self.full_scan_btn)
        row1.addWidget(self.switch_game_btn)
        row1.addWidget(self.add_game_btn)
        top_vbox.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        lbl_dir = QLabel("📂 游戏本地存档主目录:")
        lbl_dir.setObjectName("SubSectionTitle")
        row2.addWidget(lbl_dir)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(
            "请选择或通过【添加新游戏】自动识别游戏存档主目录..."
        )
        self.path_edit.editingFinished.connect(self._on_path_manual_edited)
        row2.addWidget(self.path_edit, 1)
        self.browse_btn = QPushButton("浏览目录...")
        self.browse_btn.setObjectName("ToolBtn")
        self.browse_btn.clicked.connect(self.browse_game_path)
        self.detect_btn = QPushButton("🔍 自动探测")
        self.detect_btn.setObjectName("ToolBtn")
        self.detect_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.detect_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.detect_btn.clicked.connect(self.auto_detect_current_game)
        row2.addWidget(self.detect_btn)
        self.open_dir_btn = QPushButton("↗ 打开文件夹")
        self.open_dir_btn.setObjectName("ToolBtn")
        self.open_dir_btn.clicked.connect(self.open_current_save_dir)
        row2.addWidget(self.browse_btn)
        row2.addWidget(self.open_dir_btn)
        top_vbox.addLayout(row2)
        layout.addWidget(top_card)

        workspace = QHBoxLayout()
        workspace.setSpacing(12)

        left_card = QFrame()
        left_card.setObjectName("WorkCard")
        left_box = QVBoxLayout(left_card)
        left_box.setContentsMargins(16, 16, 16, 16)
        left_box.setSpacing(10)
        left_header = QHBoxLayout()
        left_title = QLabel("🎮 当前游戏存档")
        left_title.setObjectName("CardTitle")
        left_header.addWidget(left_title)
        self.local_count_badge = QLabel("0 个目录")
        self.local_count_badge.setObjectName("CountBadge")
        left_header.addWidget(self.local_count_badge)
        left_header.addStretch(1)
        refresh_btn = QPushButton("🔄 刷新")
        refresh_btn.setObjectName("ToolBtn")
        refresh_btn.clicked.connect(self.refresh_all_lists)
        left_header.addWidget(refresh_btn)
        left_box.addLayout(left_header)
        left_sub = QLabel("勾选本机游戏中正在使用的账号存档文件夹（作为备份源或替换目标）：")
        left_sub.setObjectName("SubSectionTitle")
        left_sub.setWordWrap(True)
        left_box.addWidget(left_sub)
        self.account_list = CheckableListWidget(single_check=True)
        left_box.addWidget(self.account_list, 1)
        self.upload_cloud_btn = QPushButton("☁️ 备份选中存档到云端")
        self.upload_cloud_btn.setObjectName("CloudBtn")
        self.upload_cloud_btn.setMinimumHeight(40)
        self.upload_cloud_btn.clicked.connect(self.upload_selected_account_to_cloud)
        left_box.addWidget(self.upload_cloud_btn)

        center_frame = QFrame()
        center_frame.setFixedWidth(190)
        center_vbox = QVBoxLayout(center_frame)
        center_vbox.setContentsMargins(3, 0, 3, 0)
        center_vbox.setSpacing(0)
        center_vbox.addStretch(2)
        self.save_local_btn = ArrowTransferButton(
            main_text="保存到存档库", sub_text="备份当前游戏进度", direction="right"
        )
        self.save_local_btn.clicked.connect(self.save_selected_account)
        center_vbox.addWidget(self.save_local_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        center_vbox.addSpacing(48)
        self.replace_btn = ArrowTransferButton(
            main_text="替换游戏中存档", sub_text="注入选中库存档", direction="left"
        )
        self.replace_btn.clicked.connect(self.replace_save_to_account)
        center_vbox.addWidget(self.replace_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        center_vbox.addStretch(2)
        self.open_replace_bak_btn = QPushButton("🛡️ 打开替换备份")
        self.open_replace_bak_btn.setObjectName("ToolBtn")
        self.open_replace_bak_btn.setMinimumHeight(34)
        self.open_replace_bak_btn.clicked.connect(self.open_replace_backup_dir)
        center_vbox.addWidget(self.open_replace_bak_btn)

        right_card = QFrame()
        right_card.setObjectName("WorkCard")
        right_box = QVBoxLayout(right_card)
        right_box.setContentsMargins(16, 16, 16, 16)
        right_box.setSpacing(10)
        right_header = QHBoxLayout()
        right_header.setSpacing(6)
        right_title = QLabel("🧰 工具存档库")
        right_title.setObjectName("CardTitle")
        right_header.addWidget(right_title)
        self.saved_count_badge = QLabel("0 份备份")
        self.saved_count_badge.setObjectName("CountBadge")
        right_header.addWidget(self.saved_count_badge)
        right_header.addStretch(1)
        self.btn_switch_backup_dir = QPushButton("📁 选择其他存档")
        self.btn_switch_backup_dir.setObjectName("ToolBtn")
        self.btn_switch_backup_dir.clicked.connect(self.switch_backup_source_folder)
        right_header.addWidget(self.btn_switch_backup_dir)
        self.btn_reset_backup_dir = QPushButton("↺ 默认库")
        self.btn_reset_backup_dir.setObjectName("ToolBtn")
        self.btn_reset_backup_dir.clicked.connect(self.reset_backup_source_folder)
        self.btn_reset_backup_dir.setVisible(False)
        right_header.addWidget(self.btn_reset_backup_dir)
        open_backup_btn = QPushButton("↗ 打开库目录")
        open_backup_btn.setObjectName("ToolBtn")
        open_backup_btn.clicked.connect(self.open_archive_dir)
        right_header.addWidget(open_backup_btn)
        right_box.addLayout(right_header)
        self.backup_source_path_lbl = QLabel("📂 当前库路径: 默认 (存档/未选择游戏)")
        self.backup_source_path_lbl.setObjectName("MutedPathLabel")
        right_box.addWidget(self.backup_source_path_lbl)
        self.saved_list = CheckableListWidget(single_check=True)
        right_box.addWidget(self.saved_list, 1)

        workspace.addWidget(left_card, 10)
        workspace.addWidget(center_frame, 0)
        workspace.addWidget(right_card, 10)
        layout.addLayout(workspace, 1)
        return page

    def _build_cloud_config_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(16)

        top_card = QFrame()
        top_card.setObjectName("WorkCard")
        top_box = QVBoxLayout(top_card)
        top_box.setContentsMargins(20, 18, 20, 18)
        top_box.setSpacing(14)
        top_header = QHBoxLayout()
        title = QLabel("🌐 私有云服务 & 规则库配置")
        title.setObjectName("CardTitle")
        top_header.addWidget(title)
        top_header.addStretch(1)
        self.btn_update_manifest = QPushButton("🔄 在线更新全球游戏存档路径库 (Ludusavi)")
        self.btn_update_manifest.setObjectName("CloudBtn")
        self.btn_update_manifest.clicked.connect(self.start_download_manifest)
        top_header.addWidget(self.btn_update_manifest)
        top_box.addLayout(top_header)

        provider_row = QHBoxLayout()
        provider_label = QLabel("☁️ 云盘类型:")
        provider_label.setObjectName("SubSectionTitle")
        provider_row.addWidget(provider_label)
        self.cloud_provider_combo = QComboBox()
        self.cloud_provider_combo.setMinimumHeight(34)
        self.cloud_provider_combo.addItem(
            "WebDAV（坚果云 / Nextcloud / NAS）", "webdav"
        )
        self.cloud_provider_combo.addItem("移动云盘 139（个人云）", "yun139")
        self.cloud_provider_combo.currentIndexChanged.connect(
            self._on_cloud_provider_changed
        )
        provider_row.addWidget(self.cloud_provider_combo, 1)
        top_box.addLayout(provider_row)

        self.cloud_form_stack = QStackedWidget()

        webdav_widget = QWidget()
        form = QFormLayout(webdav_widget)
        form.setContentsMargins(0, 4, 0, 0)
        form.setSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.dav_url_edit = QLineEdit()
        self.dav_url_edit.setPlaceholderText(
            "例如：https://dav.jianguoyun.com/dav/GameSaveManager/"
        )
        self.dav_user_edit = QLineEdit()
        self.dav_user_edit.setPlaceholderText("输入您的 WebDAV 账号 / 邮箱")
        self.dav_pass_edit = QLineEdit()
        self.dav_pass_edit.setPlaceholderText("输入应用授权码或专用密码")
        self.dav_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("WebDAV 服务器地址:", self.dav_url_edit)
        form.addRow("WebDAV 认证账号:", self.dav_user_edit)
        form.addRow("WebDAV 授权密码:", self.dav_pass_edit)

        yun139_widget = QWidget()
        form139 = QFormLayout(yun139_widget)
        form139.setContentsMargins(0, 4, 0, 0)
        form139.setSpacing(12)
        form139.setLabelAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.yun139_auth_edit = QLineEdit()
        self.yun139_auth_edit.setPlaceholderText(
            "粘贴浏览器请求头 Authorization: Basic 后面的字符串"
        )
        self.yun139_auth_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.yun139_root_edit = QLineEdit("GameSaveManager")
        self.yun139_root_edit.setPlaceholderText("云盘中的存档文件夹名")
        yun139_help = QLabel(
            "获取方式：浏览器登录 yun.139.com → F12 → 网络(Network) → 任意请求 → "
            "请求头 → 复制 Authorization 中 Basic 后面的字符串。"
            "令牌剩余不足 15 天时会自动续期。"
        )
        yun139_help.setObjectName("SubSectionTitle")
        yun139_help.setWordWrap(True)
        auth_row = QHBoxLayout()
        auth_row.setSpacing(8)
        auth_row.addWidget(self.yun139_auth_edit, 1)
        self.btn_capture_auth = QPushButton("🔍 自动抓取")
        self.btn_capture_auth.setObjectName("CloudBtn")
        self.btn_capture_auth.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_capture_auth.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_capture_auth.clicked.connect(self.open_yun139_login)
        auth_row.addWidget(self.btn_capture_auth)
        form139.addRow("Authorization:", auth_row)
        form139.addRow("云文件夹名:", self.yun139_root_edit)
        form139.addRow("", yun139_help)

        self.cloud_form_stack.addWidget(webdav_widget)
        self.cloud_form_stack.addWidget(yun139_widget)
        top_box.addWidget(self.cloud_form_stack)

        dav_buttons = QHBoxLayout()
        dav_buttons.addStretch(1)
        self.btn_test_dav = QPushButton("🔌 测试连接 & 初始化云目录")
        self.btn_test_dav.clicked.connect(self.test_webdav_connection)
        self.btn_save_dav = QPushButton("💾 保存云盘配置")
        self.btn_save_dav.setObjectName("PrimaryBtn")
        self.btn_save_dav.clicked.connect(self.save_webdav_config)
        dav_buttons.addWidget(self.btn_test_dav)
        dav_buttons.addWidget(self.btn_save_dav)
        top_box.addLayout(dav_buttons)
        layout.addWidget(top_card)

        bottom_card = QFrame()
        bottom_card.setObjectName("WorkCard")
        bottom_box = QVBoxLayout(bottom_card)
        bottom_box.setContentsMargins(20, 18, 20, 18)
        bottom_box.setSpacing(12)
        bottom_header = QHBoxLayout()
        bottom_title = QLabel("☁️ 云端存档仓库管理 (勾选需要取回的云备份)")
        bottom_title.setObjectName("CardTitle")
        bottom_header.addWidget(bottom_title)
        bottom_header.addStretch(1)
        self.btn_refresh_cloud = QPushButton("🔄 刷新云端存档列表")
        self.btn_refresh_cloud.setObjectName("ToolBtn")
        self.btn_refresh_cloud.clicked.connect(self.refresh_cloud_list)
        bottom_header.addWidget(self.btn_refresh_cloud)
        bottom_box.addLayout(bottom_header)
        self.cloud_list = CheckableListWidget(single_check=True)
        bottom_box.addWidget(self.cloud_list, 1)
        download_box = QHBoxLayout()
        download_box.addStretch(1)
        self.btn_download_cloud = QPushButton("📥 下载勾选的云存档并解压至工具存档库")
        self.btn_download_cloud.setObjectName("CloudBtn")
        self.btn_download_cloud.setMinimumHeight(40)
        self.btn_download_cloud.clicked.connect(self.download_selected_cloud_save)
        download_box.addWidget(self.btn_download_cloud)
        bottom_box.addLayout(download_box)
        layout.addWidget(bottom_card, 1)
        return page

    # ------------------------------------------------------------------
    # 游戏配置
    # ------------------------------------------------------------------

    def get_active_backup_source_dir(self):
        if self.custom_backup_dir and os.path.isdir(self.custom_backup_dir):
            return self.custom_backup_dir
        if self.current_game:
            return os.path.join(self.archive_root, self.current_game)
        return ""

    def switch_backup_source_folder(self):
        os.makedirs(self.archive_root, exist_ok=True)
        chosen = QFileDialog.getExistingDirectory(
            self,
            "选择其他存档文件夹 (可选择其他游戏存档目录或包含存档子目录的文件夹)",
            self.archive_root,
        )
        if not chosen:
            return
        normalized = os.path.normpath(chosen)
        try:
            entries = os.listdir(normalized)
            subdirs = [
                d for d in entries if os.path.isdir(os.path.join(normalized, d))
            ]
            if len(subdirs) == 0 and os.path.dirname(normalized) != normalized:
                target_name = os.path.basename(normalized)
                self.custom_backup_dir = os.path.dirname(normalized)
                self.btn_reset_backup_dir.setVisible(True)
                self.refresh_saved_list(prefer_select_name=target_name)
                return
        except Exception:
            pass
        self.custom_backup_dir = normalized
        self.btn_reset_backup_dir.setVisible(True)
        self.refresh_saved_list()

    def reset_backup_source_folder(self):
        self.custom_backup_dir = ""
        self.btn_reset_backup_dir.setVisible(False)
        self.refresh_saved_list()

    def add_game_dialog(self):
        dialog = AddGameDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, path = dialog.get_data()
        if name and path:
            self.games[name] = path
            self.current_game = name
            self.custom_backup_dir = ""
            self.btn_reset_backup_dir.setVisible(False)
            self.current_game_lbl.setText(name)
            self.path_edit.setText(path)
            self.save_games_config()
            self.refresh_all_lists()
            return
        QMessageBox.warning(self, "提示", "游戏名称和存档路径均不能为空！")

    def switch_game_dialog(self):
        dialog = SwitchGameDialog(self.games, self.current_game, self)
        result = dialog.exec()
        if dialog.modified or result == QDialog.DialogCode.Accepted:
            self.games = dialog.games
            self.current_game = dialog.selected_game
            self.custom_backup_dir = ""
            self.btn_reset_backup_dir.setVisible(False)
            if self.current_game and self.current_game in self.games:
                normalized, _ = normalize_game_save_dir(self.games[self.current_game])
                self.games[self.current_game] = normalized
                self.current_game_lbl.setText(self.current_game)
                self.path_edit.setText(normalized)
            else:
                self.current_game = ""
                self.current_game_lbl.setText("未选择游戏")
                self.path_edit.clear()
            self.save_games_config()
            self.refresh_all_lists()

    def open_full_scan_dialog(self):
        dialog = FullScanDialog(self.scan_roots, self)
        result = dialog.exec()
        self.scan_roots = dialog.roots
        self.save_games_config()
        if result != QDialog.DialogCode.Accepted or not dialog.selected:
            return

        added = 0
        first_added = None
        for item in dialog.selected:
            name = str(item.get("name") or "").strip()
            normalized, _ = normalize_game_save_dir(item.get("path") or "")
            if not name or not normalized:
                continue
            existing = self.games.get(name)
            if existing and os.path.normcase(existing) == os.path.normcase(normalized):
                continue
            key = name
            suffix = 2
            while key in self.games:
                key = f"{name} ({suffix})"
                suffix += 1
            self.games[key] = normalized
            first_added = first_added or key
            added += 1

        if not added:
            QMessageBox.information(self, "导入完成", "选中的存档目录均已在游戏列表中。")
            return

        if not self.current_game or self.current_game not in self.games:
            self.current_game = first_added
            self.current_game_lbl.setText(first_added)
            self.path_edit.setText(self.games[first_added])
        self.save_games_config()
        self.refresh_all_lists()
        QMessageBox.information(
            self,
            "导入完成",
            f"已导入 {added} 个游戏的存档目录。\n"
            "可在【切换 / 管理游戏】中切换，或继续用【🔍 自动探测】微调单个游戏路径。",
        )

    def auto_detect_current_game(self):
        if not self.current_game:
            QMessageBox.warning(self, "提示", "请先选择或添加游戏，再使用自动探测。")
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            candidates, matched_name, note = detect_save_paths(
                game_name=self.current_game,
                hint_path=self.path_edit.text().strip(),
            )
        finally:
            QApplication.restoreOverrideCursor()

        if not candidates:
            QMessageBox.warning(
                self,
                "未探测到存档路径",
                f"{note}\n\n"
                "提示：可先在【添加新游戏】中使用【识别本机游戏】定位 Steam 安装目录，"
                "或直接手动浏览选择。",
            )
            return

        chosen = candidates[0]["path"]
        if len(candidates) > 1:
            items = [item["path"] for item in candidates]
            chosen, ok = QInputDialog.getItem(
                self, "选择存档目录", "检测到多个候选路径，请选择：", items, 0, False
            )
            if not ok:
                return

        normalized, adjust_msg = normalize_game_save_dir(chosen)
        self.path_edit.setText(normalized)
        self.games[self.current_game] = normalized
        self.save_games_config()
        self.refresh_all_lists()

        info_text = f"已自动填入存档目录：\n{normalized}"
        if matched_name and matched_name != self.current_game:
            info_text += f"\n\n匹配到的路径库条目：{matched_name}"
        if note:
            info_text += f"\n\n{note}"
        if adjust_msg:
            info_text += f"\n\n{adjust_msg}"
        QMessageBox.information(self, "探测成功", info_text)

    def browse_game_path(self):
        path = QFileDialog.getExistingDirectory(
            self,
            "选择游戏存档根目录",
            self.path_edit.text().strip() or os.path.expanduser("~"),
        )
        if not path:
            return
        normalized, adjust_msg = normalize_game_save_dir(path)
        self.path_edit.setText(normalized)
        if self.current_game:
            self.games[self.current_game] = normalized
            self.save_games_config()
        self.refresh_all_lists()
        if adjust_msg:
            QMessageBox.information(self, "路径已智能优化", adjust_msg)

    def _on_path_manual_edited(self):
        raw_path = self.path_edit.text().strip()
        if not raw_path:
            return
        normalized, adjust_msg = normalize_game_save_dir(raw_path)
        if normalized != raw_path:
            self.path_edit.blockSignals(True)
            self.path_edit.setText(normalized)
            self.path_edit.blockSignals(False)
        if self.current_game:
            self.games[self.current_game] = normalized
            self.save_games_config()
        self.refresh_all_lists()
        if adjust_msg:
            QMessageBox.information(self, "路径已智能优化", adjust_msg)

    def open_current_save_dir(self):
        path = self.path_edit.text().strip()
        if path and os.path.isdir(path):
            os.startfile(path)
            return
        QMessageBox.warning(self, "提示", "当前存档目录不存在或尚未设置！")

    def open_archive_dir(self):
        os.makedirs(self.archive_root, exist_ok=True)
        os.startfile(self.archive_root)

    def open_replace_backup_dir(self):
        os.makedirs(REPLACE_BACKUP_DIR, exist_ok=True)
        os.startfile(REPLACE_BACKUP_DIR)

    # ------------------------------------------------------------------
    # 列表刷新
    # ------------------------------------------------------------------

    @staticmethod
    def _is_current_logged_in_folder(folder_name, steam_user):
        if not steam_user or not folder_name:
            return False
        return folder_name in (
            steam_user.get("steamid64", ""),
            steam_user.get("account_id", ""),
        )

    def refresh_account_list(self, prefer_account_id=None):
        previous = prefer_account_id or self.account_list.get_first_checked_value()
        self.account_list.clear()
        raw_path = self.path_edit.text().strip()
        if not raw_path:
            self.local_count_badge.setText("0 个目录")
            self.account_list.add_check_item(
                "（未检测到有效的本地存档目录，请检查上方路径）", selectable=False
            )
            return

        normalized, _ = normalize_game_save_dir(raw_path)
        if normalized != raw_path:
            self.path_edit.blockSignals(True)
            self.path_edit.setText(normalized)
            self.path_edit.blockSignals(False)
            if self.current_game:
                self.games[self.current_game] = normalized
                self.save_games_config()

        if not os.path.isdir(normalized):
            self.local_count_badge.setText("0 个目录")
            self.account_list.add_check_item(
                "（未检测到有效的本地存档目录，请检查上方路径）", selectable=False
            )
            return

        steam_user = get_current_steam_user()
        folders = []
        try:
            entries = os.listdir(normalized)
        except Exception:
            entries = []
        for name in entries:
            full_path = os.path.join(normalized, name)
            if not os.path.isdir(full_path):
                continue
            try:
                mtime = datetime.fromtimestamp(os.path.getmtime(full_path)).strftime(
                    "%Y-%m-%d %H:%M:%S"
                )
            except Exception:
                mtime = "未知时间"
            is_current = self._is_current_logged_in_folder(name, steam_user)
            folders.append((name, mtime, is_current))

        folders.sort(key=lambda item: (not item[2], item[0]))
        self.local_count_badge.setText(f"{len(folders)} 个目录")
        if not folders:
            self.account_list.add_check_item(
                "（该目录下暂无存档文件夹）", selectable=False
            )
            return
        folder_names = [item[0] for item in folders]
        keep_checked = previous if previous in folder_names else None
        for index, (name, mtime, is_current) in enumerate(folders):
            login_tag = "   【🌟 当前登录账号存档】" if is_current else ""
            display = f"📁  {name}{login_tag}\n     ⏱ 最后修改时间：{mtime}"
            self.account_list.add_check_item(
                display,
                raw_value=name,
                checked=(name == keep_checked) if keep_checked else (index == 0),
            )

    def refresh_saved_list(self, prefer_select_name=None):
        self.saved_list.clear()
        dst_root = self.get_active_backup_source_dir()
        if self.custom_backup_dir:
            self.backup_source_path_lbl.setText(
                f"📂 当前库路径 (其他存档): {self.custom_backup_dir}"
            )
        elif self.current_game:
            self.backup_source_path_lbl.setText(f"📂 当前库路径 (默认): {dst_root}")
        else:
            self.backup_source_path_lbl.setText(
                "📂 当前库路径: 未选择游戏 (可点击右上【📁 选择其他存档】指定)"
            )

        if not dst_root:
            self.saved_count_badge.setText("0 份备份")
            self.saved_list.add_check_item(
                "（请先选择一款游戏，或点击右上角【📁 选择其他存档】）",
                selectable=False,
            )
            return
        if not os.path.isdir(dst_root):
            self.saved_count_badge.setText("0 份备份")
            self.saved_list.add_check_item(
                "（当前工具存档库暂无备份，可点击中间【保存到存档库】或【📁 选择其他存档】）",
                selectable=False,
            )
            return

        backups = []
        try:
            entries = os.listdir(dst_root)
        except Exception:
            entries = []
        for name in entries:
            full_path = os.path.join(dst_root, name)
            if not os.path.isdir(full_path):
                continue
            try:
                mtime_ts = os.path.getmtime(full_path)
                mtime = datetime.fromtimestamp(mtime_ts).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                mtime_ts = 0
                mtime = "未知时间"
            backups.append((name, mtime, mtime_ts))
        backups.sort(key=lambda item: item[2], reverse=True)

        self.saved_count_badge.setText(f"{len(backups)} 份备份")
        if not backups:
            self.saved_list.add_check_item(
                "（该目录下暂无存档文件夹，请检查或选择其他存档目录）",
                selectable=False,
            )
            return
        for index, (name, mtime, _) in enumerate(backups):
            is_checked = name == prefer_select_name if prefer_select_name else index == 0
            display = f"💾  {name}\n     🕒 备份保存时间：{mtime}"
            self.saved_list.add_check_item(display, raw_value=name, checked=is_checked)

    def refresh_all_lists(self):
        self.refresh_account_list()
        self.refresh_saved_list()

    # ------------------------------------------------------------------
    # 本地备份
    # ------------------------------------------------------------------

    def save_selected_account(self):
        account_id = self.account_list.get_first_checked_value()
        if not account_id or not self.current_game:
            QMessageBox.warning(
                self,
                "提示",
                "请先在左侧【当前游戏存档】中勾选需要备份的存档文件夹！",
            )
            return
        source = os.path.join(self.path_edit.text().strip(), account_id)
        if not os.path.isdir(source):
            QMessageBox.warning(self, "错误", f"源存档目录不存在：\n{source}")
            return

        dialog = SaveNameInputDialog(
            title_text="保存到工具存档库",
            default_name=account_id,
            is_cloud=False,
            game_name=self.current_game,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        final_folder_name = dialog.get_final_local_folder_name()
        target_root = os.path.join(self.archive_root, self.current_game)
        os.makedirs(target_root, exist_ok=True)
        target = os.path.join(target_root, final_folder_name)
        if os.path.exists(target):
            shutil.rmtree(target)
        try:
            shutil.copytree(source, target)
            self.custom_backup_dir = ""
            self.btn_reset_backup_dir.setVisible(False)
            self.refresh_saved_list(prefer_select_name=final_folder_name)
            QMessageBox.information(
                self, "保存成功", f"已成功备份至工具存档库：\n\n💾 {final_folder_name}"
            )
        except Exception as exc:
            QMessageBox.critical(self, "备份失败", f"备份过程中发生错误：\n{exc}")

    # ------------------------------------------------------------------
    # 云盘服务
    # ------------------------------------------------------------------

    def open_yun139_login(self):
        _dbg("open_yun139_login: enter")
        try:
            root = self.yun139_root_edit.text().strip() or "GameSaveManager"
            _dbg("open_yun139_login: creating dialog")
            dialog = Yun139LoginDialog(self, root)
            _dbg("open_yun139_login: dialog created, exec()")
            result = dialog.exec()
            _dbg(f"open_yun139_login: exec returned {result}")
            if result == QDialog.DialogCode.Accepted and dialog.token:
                self.yun139_auth_edit.setText(dialog.token)
                self.save_webdav_config(silent=True)
                QMessageBox.information(
                    self,
                    "抓取成功",
                    "已自动填充并验证移动云盘 Authorization 令牌，"
                    "可以点击【测试连接 & 初始化云目录】继续。",
                )
        except Exception as exc:
            import traceback

            _dbg("open_yun139_login: exception " + repr(exc))
            try:
                with open(
                    os.path.join(DATA_DIR, "error.log"), "a", encoding="utf-8"
                ) as log_file:
                    log_file.write(traceback.format_exc() + "\n")
            except Exception:
                pass
            QMessageBox.critical(
                self,
                "无法打开内嵌浏览器",
                f"自动抓取组件加载失败：\n{exc}\n\n"
                "可以改用【从剪贴板读取】方式。",
            )

    def _on_cloud_provider_changed(self, index):
        provider = self.cloud_provider_combo.currentData()
        self.cloud_form_stack.setCurrentIndex(1 if provider == "yun139" else 0)

    def _get_cloud_client(self):
        provider = self.cloud_provider_combo.currentData() or "webdav"
        cfg = self.load_webdav_config()

        if provider == "yun139":
            auth = self.yun139_auth_edit.text().strip() or cfg.get("yun139_auth", "")
            root = (
                self.yun139_root_edit.text().strip()
                or cfg.get("yun139_root", "GameSaveManager")
                or "GameSaveManager"
            )
            if not auth:
                QMessageBox.warning(
                    self,
                    "配置缺失",
                    "请先填写移动云盘 Authorization 令牌。\n\n"
                    "获取方式：浏览器登录 yun.139.com → F12 → 网络 → 任意请求 → "
                    "复制请求头 Authorization 中 Basic 后面的字符串。",
                )
                return None
            try:
                client = Yun139Client(auth, root)
            except Exception as exc:
                QMessageBox.critical(self, "移动云盘配置错误", str(exc))
                return None
            if client.authorization != auth:
                self.yun139_auth_edit.setText(client.authorization)
                self.save_webdav_config(silent=True)
            return client

        url = self.dav_url_edit.text().strip() or cfg.get("url", "")
        user = self.dav_user_edit.text().strip() or cfg.get("user", "")
        password = self.dav_pass_edit.text().strip() or cfg.get("pass", "")
        if not url or not user or not password:
            QMessageBox.warning(
                self,
                "配置缺失",
                "请先在【数据库与云同步】页面填写完整的 WebDAV 地址、账号与密码！",
            )
            return None
        return MiniWebDAV(url, user, password)

    def upload_selected_account_to_cloud(self):
        account_id = self.account_list.get_first_checked_value()
        if not account_id or not self.current_game:
            QMessageBox.warning(
                self,
                "提示",
                "请先在左侧【当前游戏存档】中勾选需要上传云端的存档文件夹！",
            )
            return
        client = self._get_cloud_client()
        if client is None:
            return
        source_folder = os.path.join(self.path_edit.text().strip(), account_id)
        if not os.path.isdir(source_folder):
            QMessageBox.warning(self, "目录不存在", f"未找到本地存档目录：\n{source_folder}")
            return

        name_dialog = SaveNameInputDialog(
            title_text="备份存档到云端",
            default_name=account_id,
            is_cloud=True,
            game_name=self.current_game,
            parent=self,
        )
        if name_dialog.exec() != QDialog.DialogCode.Accepted:
            return

        custom_save_label = name_dialog.get_custom_base_name()
        self.progress_dlg = CloudUploadProgressDialog(
            self.current_game, custom_save_label, self
        )
        self.upload_cloud_btn.setEnabled(False)
        self.up_worker = WebDAVUploadWorker(
            client, source_folder, self.current_game, custom_save_label
        )
        self.up_worker.progress_signal.connect(self.progress_dlg.update_progress)
        self.up_worker.finished_signal.connect(self._on_cloud_upload_finished)
        self.up_worker.start()
        self.progress_dlg.exec()

    def _on_cloud_upload_finished(self, ok, title, message):
        if hasattr(self, "progress_dlg") and self.progress_dlg:
            self.progress_dlg.accept()
        self.upload_cloud_btn.setEnabled(True)
        if ok:
            QMessageBox.information(self, title, message)
            self.refresh_cloud_list()
        else:
            QMessageBox.critical(self, title, message)

    def refresh_cloud_list(self):
        client = self._get_cloud_client()
        if client is None:
            return
        if isinstance(client, MiniWebDAV) and self.dav_url_edit.text().strip() != client.url:
            self.dav_url_edit.setText(client.url)
        self.cloud_list.clear()
        try:
            files = client.list_files()
        except Exception as exc:
            QMessageBox.critical(self, "刷新失败", f"无法连接云端服务：\n{exc}")
            return
        zip_files = [name for name in files if name.lower().endswith(".zip")]
        if not zip_files:
            self.cloud_list.add_check_item(
                "（云端仓库暂无 .zip 存档备份文件）", selectable=False
            )
            return
        for index, name in enumerate(zip_files):
            self.cloud_list.add_check_item(
                f"☁️  {name}", raw_value=name, checked=index == 0
            )

    def download_selected_cloud_save(self):
        remote_name = self.cloud_list.get_first_checked_value()
        if not remote_name:
            QMessageBox.warning(self, "提示", "请先勾选需要下载的云端存档包！")
            return
        client = self._get_cloud_client()
        if client is None:
            return

        local_tmp = os.path.join(DATA_DIR, remote_name)
        try:
            client.download_file(remote_name, local_tmp)
            base_name = remote_name[:-4] if remote_name.lower().endswith(".zip") else remote_name
            parts = base_name.split("_")
            if len(parts) >= 3:
                game_name = self.current_game if self.current_game else parts[0]
                account_and_time = "_".join(parts[1:])
                extract_target = os.path.join(
                    self.archive_root, game_name, account_and_time
                )
            else:
                target_game = self.current_game if self.current_game else "云端下载存档"
                extract_target = os.path.join(self.archive_root, target_game, base_name)
            os.makedirs(extract_target, exist_ok=True)
            safe_extract_zip(local_tmp, extract_target)
            if os.path.exists(local_tmp):
                os.remove(local_tmp)
            QMessageBox.information(
                self,
                "下载完成",
                f"云端存档已成功取回并解压至工具存档库：\n{extract_target}",
            )
            self.refresh_saved_list()
        except Exception as exc:
            if os.path.exists(local_tmp):
                try:
                    os.remove(local_tmp)
                except Exception:
                    pass
            QMessageBox.critical(self, "下载失败", f"下载或解压错误：\n{exc}")

    def test_webdav_connection(self):
        client = self._get_cloud_client()
        if client is None:
            return
        try:
            if client.test_connection():
                if isinstance(client, MiniWebDAV):
                    self.dav_url_edit.setText(client.url)
                    detail = client.url
                else:
                    detail = (
                        "移动云盘文件夹："
                        + (self.yun139_root_edit.text().strip() or "GameSaveManager")
                    )
                QMessageBox.information(
                    self, "连接成功", f"云端连接正常，目录已就绪：\n{detail}"
                )
            else:
                QMessageBox.warning(
                    self,
                    "连接失败",
                    "无法访问该云端目录，请检查配置信息。",
                )
        except Exception as exc:
            QMessageBox.critical(self, "连接失败", f"连接云端服务时发生错误：\n{exc}")

    # ------------------------------------------------------------------
    # 数据库更新
    # ------------------------------------------------------------------

    def start_download_manifest(self):
        self.btn_update_manifest.setEnabled(False)
        self.btn_update_manifest.setText("⏳ 正在更新数据库...")
        self.manifest_worker = DownloadManifestWorker()
        self.manifest_worker.finished_signal.connect(self._manifest_download_finished)
        self.manifest_worker.start()

    def _manifest_download_finished(self, ok, message):
        self.btn_update_manifest.setEnabled(True)
        self.btn_update_manifest.setText("🔄 在线更新全球游戏存档路径库 (Ludusavi)")
        if ok:
            QMessageBox.information(self, "更新成功", message)
        else:
            QMessageBox.critical(self, "更新失败", message)

    # ------------------------------------------------------------------
    # 替换存档
    # ------------------------------------------------------------------

    def _resolve_target_steamid64(self, dst_folder, target_folder_name):
        if (
            target_folder_name.startswith("7656")
            and len(target_folder_name) == 17
            and target_folder_name.isdigit()
        ):
            return target_folder_name
        if target_folder_name.isdigit() and 7 <= len(target_folder_name) <= 12:
            return str(76561197960265728 + int(target_folder_name))

        detected_id, _, _ = detect_steamid_in_folder(dst_folder)
        if detected_id:
            return detected_id

        parts = os.path.normpath(dst_folder).split(os.sep)
        for index, part in enumerate(parts):
            if part.startswith("7656") and len(part) == 17 and part.isdigit():
                return part
            if part.lower() == "userdata" and index + 1 < len(parts):
                account_part = parts[index + 1]
                if account_part.isdigit() and int(account_part) > 0:
                    if len(account_part) <= 12:
                        return str(76561197960265728 + int(account_part))
                    return account_part

        current_user = get_current_steam_user()
        if current_user and current_user.get("steamid64"):
            return current_user["steamid64"]
        return None

    def _auto_backup_target_before_replace(self, dst_folder, target_id):
        os.makedirs(REPLACE_BACKUP_DIR, exist_ok=True)
        time_str = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        game_label = self.current_game if self.current_game else "未知游戏"
        safe_game = re.sub(r'[\\/:*?"<>|]+', "_", game_label)
        safe_target = re.sub(r'[\\/:*?"<>|]+', "_", target_id)
        backup_name = f"{time_str}备份_{safe_game}_{safe_target}"
        backup_path = os.path.join(REPLACE_BACKUP_DIR, backup_name)
        suffix = 1
        while os.path.exists(backup_path):
            backup_path = os.path.join(REPLACE_BACKUP_DIR, f"{backup_name}_{suffix}")
            suffix += 1
        shutil.copytree(dst_folder, backup_path)
        return backup_path

    def replace_save_to_account(self):
        saved_id = self.saved_list.get_first_checked_value()
        target_id = self.account_list.get_first_checked_value()
        _dbg(f"replace: saved={saved_id!r} target={target_id!r}")
        if not saved_id or not target_id:
            QMessageBox.warning(
                self,
                "提示",
                "请确保：\n"
                "1. 在右侧【工具存档库】勾选了要使用的备份存档；\n"
                "2. 在左侧【当前游戏存档】勾选了要被替换的游戏存档目录！",
            )
            return

        source_base_dir = self.get_active_backup_source_dir()
        if not source_base_dir:
            QMessageBox.warning(self, "提示", "未找到有效的源存档目录！")
            return
        source_folder = os.path.join(source_base_dir, saved_id)
        target_folder = os.path.join(self.path_edit.text().strip(), target_id)
        if not os.path.isdir(source_folder):
            QMessageBox.warning(self, "错误", f"源存档文件夹不存在：\n{source_folder}")
            return
        if not os.path.isdir(target_folder):
            QMessageBox.warning(self, "错误", f"目标游戏存档文件夹不存在：\n{target_folder}")
            return

        reply = QMessageBox.question(
            self,
            "替换游戏中存档确认",
            f"确定要将右侧存档库中的【{saved_id}】替换到左侧游戏存档【{target_id}】吗？\n\n"
            f"📂 源存档 (右): {source_folder}\n"
            f"🎮 目标存档 (左): {target_folder}\n\n"
            "🛡️ 保险机制：替换前将自动把目标原存档备份至【替换备份】文件夹；\n"
            "✨ 精准规则：仅替换双方共有的同名同类型文件（目标目录为空时完整恢复），"
            "并自动完成 SteamID 注入！\n"
            "⚠️ 请先退出游戏，避免存档文件被占用。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            backup_path = self._auto_backup_target_before_replace(target_folder, target_id)
            target_steamid = self._resolve_target_steamid64(target_folder, target_id)
            source_steamid, _, _ = detect_steamid_in_folder(source_folder)
            if not source_steamid:
                match = re.search(r"(7656119\d{10})", saved_id)
                if match:
                    source_steamid = match.group(1)

            dst_file_index = {}
            for root, _, files in os.walk(target_folder):
                for filename in files:
                    key = filename.lower()
                    dst_file_index.setdefault(key, []).append(
                        os.path.join(root, filename)
                    )
            target_is_empty = not dst_file_index

            replaced_count = 0
            skipped_count = 0
            patched_id_count = 0
            for root, _, files in os.walk(source_folder):
                for filename in files:
                    source_file = os.path.join(root, filename)
                    rel_path = os.path.relpath(source_file, source_folder)
                    direct_target = os.path.join(target_folder, rel_path)
                    if os.path.isfile(direct_target):
                        write_targets = [direct_target]
                    elif filename.lower() in dst_file_index:
                        write_targets = dst_file_index[filename.lower()]
                    elif target_is_empty:
                        # 目标账号目录还没有存档时，完整恢复而不是跳过
                        os.makedirs(os.path.dirname(direct_target), exist_ok=True)
                        write_targets = [direct_target]
                    else:
                        skipped_count += 1
                        continue

                    with open(source_file, "rb") as f:
                        raw_bytes = f.read()
                    patched_bytes, was_patched = patch_steamid_in_bytes(
                        raw_bytes, target_steamid, source_steamid
                    )
                    if was_patched:
                        patched_id_count += 1
                    for write_target in write_targets:
                        with open(write_target, "wb") as f:
                            f.write(patched_bytes)
                    replaced_count += 1

            if replaced_count == 0:
                _dbg("replace: nothing replaced, skipped=" + str(skipped_count))
                QMessageBox.warning(
                    self,
                    "没有发生替换",
                    "目标账号目录中没有找到可替换的存档文件，游戏存档未被修改。\n\n"
                    f"🎯 你勾选的左侧目录：{target_id}\n"
                    f"📂 完整路径：{target_folder}\n\n"
                    "请确认勾选的是当前游戏真正使用的账号文件夹"
                    "（带有【🌟 当前登录账号存档】标记的那个），"
                    "并且替换前已退出游戏。",
                )
                self.refresh_account_list(prefer_account_id=target_id)
                return

            summary = (
                "游戏中存档替换已完成！\n\n"
                f"🛡️ 替换前原存档已自动备份至：\n   {backup_path}\n\n"
                f"🎯 目标账号目录：{target_id}\n"
                f"🎮 目标游戏目录：{target_folder}\n"
                f"🔄 成功替换共有同名文件：{replaced_count} 个\n"
            )
            if skipped_count > 0:
                summary += f"⏭️ 跳过目标目录不存在的文件：{skipped_count} 个\n"
            if target_steamid:
                summary += (
                    f"🔐 目标 SteamID64：{target_steamid} "
                    f"(已注入修改 {patched_id_count} 个文件)"
                )
            _dbg(
                f"replace: done target={target_id} replaced={replaced_count} "
                f"skipped={skipped_count} patched={patched_id_count}"
            )
            QMessageBox.information(self, "替换成功", summary)
            self.refresh_account_list(prefer_account_id=target_id)
        except Exception as exc:
            _dbg("replace: exception " + repr(exc))
            QMessageBox.critical(self, "替换失败", f"替换过程中发生错误：\n{exc}")

    # ------------------------------------------------------------------
    # 配置持久化
    # ------------------------------------------------------------------

    def load_all_configs(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                games = data.get("games") or {}
                if isinstance(games, dict):
                    self.games = {str(k): str(v) for k, v in games.items()}
                self.current_game = str(data.get("current_game") or "")
                self.current_theme = "light" if data.get("theme") == "light" else "dark"
                roots = data.get("scan_roots") or []
                if isinstance(roots, list):
                    self.scan_roots = [str(item) for item in roots if str(item).strip()]
            except Exception:
                pass

        if self.current_game and self.current_game in self.games:
            normalized, _ = normalize_game_save_dir(self.games[self.current_game])
            self.games[self.current_game] = normalized
            self.current_game_lbl.setText(self.current_game)
            self.path_edit.setText(normalized)
        else:
            self.current_game = ""
            self.current_game_lbl.setText("未选择游戏")
            self.path_edit.clear()

        webdav_cfg = self.load_webdav_config()
        provider = webdav_cfg.get("provider", "webdav")
        provider_index = self.cloud_provider_combo.findData(provider)
        self.cloud_provider_combo.setCurrentIndex(
            provider_index if provider_index >= 0 else 0
        )
        self.cloud_form_stack.setCurrentIndex(1 if provider == "yun139" else 0)
        self.dav_url_edit.setText(webdav_cfg.get("url", ""))
        self.dav_user_edit.setText(webdav_cfg.get("user", ""))
        self.dav_pass_edit.setText(webdav_cfg.get("pass", ""))
        self.yun139_auth_edit.setText(webdav_cfg.get("yun139_auth", ""))
        self.yun139_root_edit.setText(
            webdav_cfg.get("yun139_root", "GameSaveManager") or "GameSaveManager"
        )

    def save_games_config(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        data = {
            "games": self.games,
            "current_game": self.current_game,
            "theme": self.current_theme,
            "scan_roots": self.scan_roots,
        }
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load_webdav_config(self):
        if not os.path.exists(WEBDAV_CONFIG_FILE):
            return {}
        try:
            with open(WEBDAV_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def save_webdav_config(self, silent=False):
        data = {
            "provider": self.cloud_provider_combo.currentData() or "webdav",
            "url": self.dav_url_edit.text().strip(),
            "user": self.dav_user_edit.text().strip(),
            "pass": self.dav_pass_edit.text().strip(),
            "yun139_auth": self.yun139_auth_edit.text().strip(),
            "yun139_root": self.yun139_root_edit.text().strip()
            or "GameSaveManager",
        }
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(WEBDAV_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        if not silent:
            QMessageBox.information(self, "保存成功", "云盘配置已保存到本地。")


def main():
    _dbg(f"app start frozen={getattr(sys, 'frozen', False)}")
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    app.setStyle(NoFocusProxyStyle())
    app.setWindowIcon(get_app_icon())
    core.ensure_runtime_data()
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
