# -*- coding: utf-8 -*-
"""槿篱存档 - 核心逻辑（Steam 识别、路径解析、SteamID 注入、WebDAV）"""

import base64
import glob
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import ssl
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import winreg
import zipfile
from datetime import datetime
from pathlib import Path
import xml.etree.ElementTree as ET

from PySide6.QtCore import QThread, Signal

APP_NAME = "槿篱存档"
CURRENT_VERSION = "1.0.0"

DEFAULT_WEBDAV_SUBDIR = "GameSaveManager"
MANIFEST_URL = "https://raw.githubusercontent.com/mtkennerly/ludusavi-manifest/master/data/manifest.yaml"


def get_app_base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.argv[0])
    return os.path.dirname(os.path.abspath(__file__))


BASE_DIR = get_app_base_dir()


def get_bundle_dir():
    """PyInstaller 打包后资源位于 _MEIPASS；源码运行时即项目目录。"""
    return getattr(sys, "_MEIPASS", BASE_DIR)


DATA_DIR = os.path.join(BASE_DIR, "配置数据")
IMG_DIR = os.path.join(DATA_DIR, "img")
STYLE_DIR = os.path.join(DATA_DIR, "style")
SAVE_DIR = os.path.join(BASE_DIR, "存档")
REPLACE_BACKUP_DIR = os.path.join(BASE_DIR, "替换备份")
MANIFEST_FILE = os.path.join(DATA_DIR, "manifest.yaml")
CONFIG_FILE = os.path.join(DATA_DIR, "game_config.json")
WEBDAV_CONFIG_FILE = os.path.join(DATA_DIR, "webdav_config.json")
CHECK_ICON_FILE = os.path.join(IMG_DIR, "check_icon.svg")
DARK_QSS_FILE = os.path.join(STYLE_DIR, "dark.qss")
LIGHT_QSS_FILE = os.path.join(STYLE_DIR, "light.qss")

for _d in (DATA_DIR, IMG_DIR, STYLE_DIR, SAVE_DIR, REPLACE_BACKUP_DIR):
    os.makedirs(_d, exist_ok=True)


def ensure_ui_assets():
    """补齐勾选框所需的矢量对勾图标。"""
    if os.path.exists(CHECK_ICON_FILE):
        return
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        'stroke="#FFFFFF" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="20 6 9 17 4 12"></polyline></svg>'
    )
    try:
        with open(CHECK_ICON_FILE, "w", encoding="utf-8") as f:
            f.write(svg)
    except Exception:
        pass


def ensure_runtime_data():
    """首次运行时，把打包内置的主题与路径库复制到可写的程序目录。"""
    ensure_ui_assets()
    bundle_dir = get_bundle_dir()
    if os.path.normcase(os.path.normpath(bundle_dir)) == os.path.normcase(
        os.path.normpath(BASE_DIR)
    ):
        return

    pairs = [
        (os.path.join(bundle_dir, "配置数据", "manifest.yaml"), MANIFEST_FILE),
        (os.path.join(bundle_dir, "配置数据", "style", "dark.qss"), DARK_QSS_FILE),
        (os.path.join(bundle_dir, "配置数据", "style", "light.qss"), LIGHT_QSS_FILE),
        (
            os.path.join(bundle_dir, "配置数据", "img", "check_icon.svg"),
            CHECK_ICON_FILE,
        ),
    ]
    for source, target in pairs:
        if not os.path.isfile(source) or os.path.exists(target):
            continue
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Steam 环境识别
# ---------------------------------------------------------------------------

def get_steam_install_path():
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in ("Software\\Valve\\Steam", "Software\\WOW6432Node\\Valve\\Steam"):
            try:
                with winreg.OpenKey(hive, sub) as key:
                    for value_name in ("SteamPath", "InstallPath"):
                        try:
                            value, _ = winreg.QueryValueEx(key, value_name)
                        except OSError:
                            continue
                        if value and os.path.isdir(value):
                            return os.path.normpath(value)
            except OSError:
                continue
    return ""


def get_current_steam_user():
    """返回 {'steamid64', 'account_id', 'steam_path'}，读不到时字段为空字符串。"""
    info = {"steamid64": "", "account_id": "", "steam_path": get_steam_install_path() or ""}
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, "Software\\Valve\\Steam\\ActiveProcess"
        ) as key:
            active_user, _ = winreg.QueryValueEx(key, "ActiveUser")
        if isinstance(active_user, int) and active_user > 0:
            info["account_id"] = str(active_user)
            info["steamid64"] = str(76561197960265728 + active_user)
            return info
    except OSError:
        pass

    steam_path = info["steam_path"]
    if steam_path:
        vdf_path = os.path.join(steam_path, "config", "loginusers.vdf")
        try:
            content = Path(vdf_path).read_text(encoding="utf-8-sig", errors="ignore")
            pattern = r'"(\d{17})"\s*\{((?:[^{}"]|"[^"]*")*)"MostRecent"\s*"1"'
            match = re.search(pattern, content, re.DOTALL)
            if match:
                info["steamid64"] = match.group(1)
                info["account_id"] = str(int(match.group(1)) - 76561197960265728)
        except Exception:
            pass
    return info


def get_all_steam_library_dirs():
    steam_root = get_steam_install_path()
    library_dirs = []
    if steam_root:
        library_dirs.append(steam_root)
    if not steam_root:
        return library_dirs

    vdf_files = [
        os.path.join(steam_root, "steamapps", "libraryfolders.vdf"),
        os.path.join(steam_root, "config", "libraryfolders.vdf"),
    ]
    for vdf_file in vdf_files:
        if not os.path.isfile(vdf_file):
            continue
        try:
            content = Path(vdf_file).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for match in re.finditer(r'"path"\s+"([^"]+)"', content, re.IGNORECASE):
            raw_path = match.group(1).replace("\\\\", "\\")
            norm_path = os.path.normpath(raw_path)
            if os.path.isdir(norm_path):
                library_dirs.append(norm_path)

    unique = []
    seen = set()
    for item in library_dirs:
        key = os.path.normcase(os.path.normpath(item))
        if key in seen:
            continue
        seen.add(key)
        unique.append(os.path.normpath(item))
    return unique


def scan_installed_steam_games():
    library_dirs = get_all_steam_library_dirs()
    if not library_dirs:
        return []

    ignore_appids = {"228980"}
    ignore_keywords = (
        "steamworks common redistributables",
        "steam linux runtime",
        "proton ",
        "steamvr",
        "wallpaper engine",
        "soundtrack",
    )
    games_map = {}

    for lib_dir in library_dirs:
        steamapps_dir = os.path.join(lib_dir, "steamapps")
        if not os.path.isdir(steamapps_dir):
            continue
        try:
            entries = os.listdir(steamapps_dir)
        except Exception:
            continue
        for fname in entries:
            if not (fname.startswith("appmanifest_") and fname.endswith(".acf")):
                continue
            acf_path = os.path.join(steamapps_dir, fname)
            try:
                content = Path(acf_path).read_text(encoding="utf-8-sig", errors="ignore")
            except Exception:
                continue
            m_appid = re.search(r'"appid"\s+"(\d+)"', content)
            m_name = re.search(r'"name"\s+"([^"]*)"', content)
            m_install = re.search(r'"installdir"\s+"([^"]*)"', content)
            if not (m_appid and m_name):
                continue
            appid = m_appid.group(1)
            name = m_name.group(1).strip()
            if not appid or not name:
                continue
            if appid in ignore_appids:
                continue
            lowered = name.lower()
            if any(keyword in lowered for keyword in ignore_keywords):
                continue
            install_dir = m_install.group(1) if m_install else ""
            install_path = ""
            if install_dir:
                candidate = os.path.join(steamapps_dir, "common", install_dir)
                if os.path.isdir(candidate):
                    install_path = os.path.normpath(candidate)
            games_map[appid] = {
                "appid": appid,
                "name": name,
                "install_path": install_path,
                "library": lib_dir,
            }
    return sorted(games_map.values(), key=lambda x: x["name"].lower())


def find_game_install_path_smart(target_appid, relative_subpath_hint=""):
    target_appid = str(target_appid).strip()
    for game in scan_installed_steam_games():
        if game["appid"] != target_appid:
            continue
        install_path = game.get("install_path")
        if install_path and os.path.isdir(install_path):
            return install_path

    if relative_subpath_hint:
        clean_rel = relative_subpath_hint.lstrip("/\\").split("<")[0].rstrip("/\\")
        first_seg = clean_rel.split("/")[0].split("\\")[0].strip()
        if first_seg:
            for lib_dir in get_all_steam_library_dirs():
                common_dir = os.path.join(lib_dir, "steamapps", "common")
                if not os.path.isdir(common_dir):
                    continue
                try:
                    for folder in os.listdir(common_dir):
                        candidate_base = os.path.join(common_dir, folder)
                        if not os.path.isdir(candidate_base):
                            continue
                        if os.path.exists(os.path.join(candidate_base, first_seg)):
                            return os.path.normpath(candidate_base)
                except Exception:
                    continue
    return ""


def _is_76_steamid_folder(name):
    return bool(name and name.startswith("76") and name.isdigit() and len(name) >= 15)


def _is_account_id_folder(name):
    if not name or not name.isdigit():
        return False
    if _is_76_steamid_folder(name):
        return True
    return 7 <= len(name) <= 12


def normalize_game_save_dir(raw_path):
    """把用户选择的路径纠正为“包含账号子目录的游戏存档根目录”。"""
    if not raw_path:
        return "", None
    p = os.path.normpath(raw_path.strip())
    notes = []

    while True:
        cur_name = os.path.basename(p)
        parent_dir = os.path.dirname(p)
        parent_name = os.path.basename(parent_dir).lower() if parent_dir else ""
        if not parent_dir or parent_dir == p:
            break
        if _is_76_steamid_folder(cur_name) or (
            _is_account_id_folder(cur_name) and parent_name != "userdata"
        ):
            p = parent_dir
            notes.append(
                f"↩️ 识别到【{cur_name}】为 SteamID 存档文件夹，已自动回退至上级主目录：\n   {p}\n"
                f"   （列表将直接展示【{cur_name}】文件夹）"
            )
        else:
            break

    if os.path.isfile(p):
        p = os.path.dirname(p)
        notes.append(f"检测到路径指向具体文件，已定位至所属目录：{p}")
    elif not os.path.exists(p):
        parent = os.path.dirname(p)
        if os.path.isdir(parent):
            p = parent

    if not os.path.isdir(p):
        return p, ("\n".join(notes) if notes else None)

    try:
        entries = os.listdir(p)
        subdirs = [d for d in entries if os.path.isdir(os.path.join(p, d))]
        files = [f for f in entries if os.path.isfile(os.path.join(p, f))]
        if len(subdirs) == 1 and not _is_account_id_folder(subdirs[0]):
            single_name = subdirs[0]
            single_path = os.path.join(p, single_name)
            inner_entries = os.listdir(single_path)
            inner_subdirs = [
                d for d in inner_entries if os.path.isdir(os.path.join(single_path, d))
            ]
            p = single_path
            notes.append(
                f"📂 检测到单层容器目录【{single_name}】内含账号存档文件夹，"
                f"已自动深入补全路径为：\n   {p}"
            )
            entries = inner_entries
            subdirs = inner_subdirs
            files = [f for f in entries if os.path.isfile(os.path.join(p, f))]
        if len(subdirs) == 0:
            parent_dir = os.path.dirname(p)
            cur_folder_name = os.path.basename(p)
            if parent_dir and parent_dir != p:
                p = parent_dir
                notes.append(
                    f"↩️ 检测到【{cur_folder_name}】下直接为存档文件（无子文件夹），"
                    f"已自动向上回退一级至：\n   {p}\n"
                    f"   （现在【{cur_folder_name}】将作为存档文件夹展示在列表中）"
                )
    except Exception:
        pass

    return p, ("\n".join(notes) if notes else None)


# ---------------------------------------------------------------------------
# Ludusavi manifest 解析
# ---------------------------------------------------------------------------

def _resolve_store_user_id_smartly(path_with_placeholder, steam_info):
    steamid64 = steam_info.get("steamid64", "") if steam_info else ""
    account_id = steam_info.get("account_id", "") if steam_info else ""
    prefix_before_id = path_with_placeholder.split("<storeUserId>")[0]
    after_id = path_with_placeholder.split("<storeUserId>", 1)[1].strip("/\\")
    parent_dir = os.path.normpath(prefix_before_id.rstrip("/\\"))

    if not after_id and "userdata" not in parent_dir.lower():
        note = f"🔗 识别到该游戏以 SteamID 文件夹存放存档，已自动定位于上级主目录：\n   {parent_dir}"
        if steamid64:
            note += f"\n   (当前登录账号 SteamID64: {steamid64})"
        return parent_dir, note

    chosen_id = ""
    id_type_desc = ""
    if os.path.isdir(parent_dir):
        try:
            existing_subs = [
                d for d in os.listdir(parent_dir)
                if os.path.isdir(os.path.join(parent_dir, d))
            ]
        except Exception:
            existing_subs = []
        if steamid64 and steamid64 in existing_subs:
            chosen_id = steamid64
            id_type_desc = f"SteamID64 ({steamid64})"
        elif account_id and account_id in existing_subs:
            chosen_id = account_id
            id_type_desc = f"Account ID ({account_id})"
        else:
            for sub in existing_subs:
                if _is_76_steamid_folder(sub):
                    chosen_id = sub
                    id_type_desc = f"本地已存在的 SteamID64 ({sub})"
                    break
            if not chosen_id:
                for sub in existing_subs:
                    if sub.isdigit() and 7 <= len(sub) <= 12:
                        chosen_id = sub
                        id_type_desc = f"本地已存在的 Account ID ({sub})"
                        break

    if not chosen_id:
        if "userdata" in parent_dir.lower():
            chosen_id = account_id or steamid64
            id_type_desc = f"Account ID ({chosen_id})"
        else:
            chosen_id = steamid64 or account_id
            id_type_desc = f"SteamID64 ({chosen_id})"

    if chosen_id:
        resolved = path_with_placeholder.replace("<storeUserId>", chosen_id)
        return resolved, f"🔗 已智能匹配账号标识：{id_type_desc}"
    return parent_dir, "⚠️ 未检测到登录账号，已直接定位至账号上级目录"


def search_manifest_by_appid(target_appid, selected_install_path=""):
    """在 Ludusavi 清单中按 AppID 查找 Windows/Steam 存档路径。"""
    if not os.path.isfile(MANIFEST_FILE):
        return None, None, None

    user_home = str(Path.home())
    steam_info = get_current_steam_user()
    steam_install_dir = (
        (steam_info.get("steam_path") if steam_info else None) or get_steam_install_path()
    )
    mapping = {
        "<winAppData>": os.environ.get("APPDATA", os.path.join(user_home, "AppData", "Roaming")),
        "<winLocalAppData>": os.environ.get(
            "LOCALAPPDATA", os.path.join(user_home, "AppData", "Local")
        ),
        "<winDocuments>": os.path.join(user_home, "Documents"),
        "<home>": user_home,
        "<winSavedGames>": os.path.join(user_home, "Saved Games"),
    }
    target_appid = str(target_appid).strip()

    current_game = None
    current_steam_id = None
    current_files = {}
    current_path = None
    in_files = False
    in_steam = False
    last_section = None

    def resolve_candidate_path(raw_path):
        resolved = re.sub(r"[/\\]+\*+.*$", "", raw_path)
        for key, value in mapping.items():
            resolved = resolved.replace(key, value)
        extra_notes = []

        if "<base>" in resolved:
            after_base = resolved.split("<base>", 1)[1]
            game_base_dir = selected_install_path or find_game_install_path_smart(
                target_appid, after_base
            )
            if game_base_dir:
                resolved = resolved.replace("<base>", game_base_dir)
                extra_notes.append(f"📦 已自动定位游戏安装目录 (<base>)：\n   {game_base_dir}")
            else:
                extra_notes.append(
                    "⚠️ 本机未扫描到该游戏的安装目录 (<base>)，"
                    "请先点击【识别本机游戏】或手动浏览"
                )
        if "<root>" in resolved:
            if steam_install_dir:
                resolved = resolved.replace("<root>", steam_install_dir)
            else:
                extra_notes.append("⚠️ 未能从注册表读取到 Steam 安装目录 (<root>)")
        if "<storeUserId>" in resolved:
            resolved, id_note = _resolve_store_user_id_smartly(resolved, steam_info)
            if id_note:
                extra_notes.append(id_note)

        return os.path.normpath(resolved), "\n".join(extra_notes)

    def evaluate_current_game():
        if current_steam_id != target_appid:
            return None
        clean_name = current_game.strip("\"'") if current_game else ""
        candidates = []
        for raw_path, meta in current_files.items():
            os_list = meta["os"]
            store_list = meta["store"]
            tags = meta["tags"]
            is_strictly_win = os_list == ["windows"]
            has_store_userid = "<storeUserId>" in raw_path
            is_win_compatible = os_list == ["windows"] or len(os_list) == 0
            is_valid_store = len(store_list) == 0 or "steam" in store_list
            is_save = "save" in tags or "config" not in tags
            if not is_valid_store or not is_save:
                continue
            if is_strictly_win or (has_store_userid and is_win_compatible):
                resolved, note = resolve_candidate_path(raw_path)
                priority = 0 if is_strictly_win else 1
                candidates.append((priority, resolved, clean_name, note))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        for _, resolved, clean_name, note in candidates:
            if os.path.exists(resolved) or os.path.isdir(os.path.dirname(resolved)):
                return resolved, clean_name, note
        _, resolved, clean_name, note = candidates[0]
        return resolved, clean_name, note

    try:
        with open(MANIFEST_FILE, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                indent = len(line) - len(line.lstrip(" "))

                if indent == 0 and stripped.endswith(":"):
                    result = evaluate_current_game()
                    if result:
                        return result
                    current_game = stripped[:-1].strip().strip("\"'")
                    current_steam_id = None
                    current_files = {}
                    current_path = None
                    in_files = False
                    in_steam = False
                    last_section = None
                    continue

                if indent == 2:
                    in_files = stripped == "files:"
                    in_steam = stripped == "steam:"
                    last_section = None
                    continue

                if in_steam and indent == 4:
                    if stripped.startswith("id:"):
                        current_steam_id = stripped.split(":", 1)[1].strip().strip("\"'")
                    continue

                if not in_files:
                    continue

                if indent == 4:
                    if stripped.endswith(":"):
                        raw_key = stripped[:-1].strip()
                        if len(raw_key) >= 2 and raw_key[0] == raw_key[-1] and raw_key[0] in "\"'":
                            raw_key = raw_key[1:-1]
                        current_path = raw_key
                        current_files[current_path] = {"os": [], "store": [], "tags": []}
                        last_section = None
                    continue

                if indent == 6 and current_path:
                    if stripped == "tags:":
                        last_section = "tags"
                    elif stripped == "when:":
                        last_section = "when"
                    else:
                        last_section = None
                    continue

                if indent < 8 or not current_path or not last_section:
                    continue

                if last_section == "tags" and stripped.startswith("-"):
                    current_files[current_path]["tags"].append(stripped[1:].strip())
                elif last_section == "when":
                    if "os:" in stripped:
                        current_files[current_path]["os"].append(
                            stripped.split("os:", 1)[1].strip().strip("\"'")
                        )
                    if "store:" in stripped:
                        current_files[current_path]["store"].append(
                            stripped.split("store:", 1)[1].strip().strip("\"'")
                        )

        result = evaluate_current_game()
        if result:
            return result
    except Exception as exc:
        print(f"解析 manifest 出错: {exc}")
    return None, None, None


# ---------------------------------------------------------------------------
# 通用自动探测：游戏名 / AppID → Steam 库 + Ludusavi 清单
# ---------------------------------------------------------------------------

def _manifest_normalize(text):
    value = (text or "").strip().strip("\"'").lower()
    value = value.replace("™", "").replace("®", "")
    value = re.sub(r"\((tm|r|c)\)", " ", value)
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", value)


def _manifest_key(stripped):
    """从 'Key: value' / 'Key:' / 'Key: {}' 中取出键名（支持引号包裹）。"""
    if stripped.startswith('"'):
        end = stripped.find('"', 1)
        if end > 0:
            return stripped[1:end]
    if stripped.startswith("'"):
        end = stripped.find("'", 1)
        if end > 0:
            return stripped[1:end]
    return stripped.split(":", 1)[0].strip()


def _iter_manifest_entries():
    """逐条产出 (游戏名, steam_id, installDirs, files)。

    files 中每项为 (路径模板, tags, when_os, when_store)。
    """
    if not os.path.isfile(MANIFEST_FILE):
        return

    game = ""
    steam_id = ""
    install_dirs = []
    files = []
    section = ""
    cur_path = None
    cur_tags, cur_os, cur_store = [], [], []
    list_kind = ""

    def commit_file():
        nonlocal cur_path, cur_tags, cur_os, cur_store, list_kind
        if cur_path:
            files.append((cur_path, list(cur_tags), list(cur_os), list(cur_store)))
        cur_path = None
        cur_tags, cur_os, cur_store = [], [], []
        list_kind = ""

    try:
        with open(MANIFEST_FILE, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                indent = len(line) - len(line.lstrip(" "))

                if indent == 0 and stripped.endswith(":"):
                    commit_file()
                    if game:
                        yield game, steam_id, list(install_dirs), list(files)
                    game = stripped[:-1].strip().strip("\"'")
                    steam_id, install_dirs, files = "", [], []
                    section = ""
                    continue

                if indent == 2:
                    section = stripped.rstrip(":").strip()
                    continue

                if section == "steam" and indent == 4 and stripped.startswith("id:"):
                    steam_id = stripped.split(":", 1)[1].strip().strip("\"'")
                    continue

                if section == "installDir" and indent == 4:
                    key = _manifest_key(stripped)
                    if key:
                        install_dirs.append(key)
                    continue

                if section != "files":
                    continue

                if indent == 4 and stripped.endswith(":"):
                    commit_file()
                    raw_key = stripped[:-1].strip()
                    if len(raw_key) >= 2 and raw_key[0] == raw_key[-1] and raw_key[0] in "\"'":
                        raw_key = raw_key[1:-1]
                    cur_path = raw_key
                    continue

                if indent == 6 and cur_path:
                    if stripped == "tags:":
                        list_kind = "tags"
                    elif stripped == "when:":
                        list_kind = "when"
                    else:
                        list_kind = ""
                    continue

                if indent >= 8 and cur_path and list_kind:
                    if list_kind == "tags" and stripped.startswith("-"):
                        cur_tags.append(stripped[1:].strip().strip("\"'"))
                    elif list_kind == "when":
                        if "os:" in stripped:
                            cur_os.append(stripped.split("os:", 1)[1].strip().strip("\"'"))
                        if "store:" in stripped:
                            cur_store.append(stripped.split("store:", 1)[1].strip().strip("\"'"))
    except Exception as exc:
        print(f"解析 manifest 出错: {exc}")
        return

    commit_file()
    if game:
        yield game, steam_id, install_dirs, files


def _manifest_expand_path(raw_path, base_dir, steam_root, steam_info):
    home = os.path.expanduser("~")
    replacements = {
        "<home>": home,
        "<winAppData>": os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming")),
        "<winLocalAppData>": os.environ.get(
            "LOCALAPPDATA", os.path.join(home, "AppData", "Local")
        ),
        "<winLocalAppDataLow>": os.path.join(home, "AppData", "LocalLow"),
        "<winDocuments>": os.path.join(home, "Documents"),
        "<winSavedGames>": os.path.join(home, "Saved Games"),
        "<winPublic>": os.environ.get("PUBLIC", "C:\\Users\\Public"),
        "<winProgramData>": os.environ.get("PROGRAMDATA", "C:\\ProgramData"),
        "<winDir>": os.environ.get("WINDIR", "C:\\Windows"),
        "<osUserName>": os.environ.get("USERNAME", ""),
        "<xdgData>": os.environ.get("XDG_DATA_HOME", os.path.join(home, ".local", "share")),
        "<xdgConfig>": os.environ.get("XDG_CONFIG_HOME", os.path.join(home, ".config")),
    }
    resolved = raw_path
    for key, value in replacements.items():
        resolved = resolved.replace(key, value)
    if base_dir:
        resolved = resolved.replace("<base>", base_dir)
        resolved = resolved.replace("<game>", os.path.basename(base_dir))
    if steam_root:
        resolved = resolved.replace("<root>", steam_root)

    if "<storeUserId>" in resolved:
        if "userdata" in resolved.lower().replace("\\", "/"):
            store_id = steam_info.get("account_id") or steam_info.get("steamid64", "")
        else:
            store_id = steam_info.get("steamid64") or steam_info.get("account_id", "")
        if store_id:
            resolved = resolved.replace("<storeUserId>", store_id)
    return os.path.normpath(resolved)


def _existing_dirs_for_pattern(path):
    """把清单路径按 glob 展开，返回真实存在的目录集合。"""
    has_magic = any(ch in path for ch in "*?[")
    matches = glob.glob(path, recursive=True) if has_magic else (
        [path] if os.path.exists(path) else []
    )
    if not matches and has_magic:
        prefix = re.sub(r"[/\\][^/\\]*[*?\[].*$", "", path)
        if prefix and os.path.isdir(prefix):
            matches = [prefix]

    dirs = []
    for item in matches:
        folder = item if os.path.isdir(item) else os.path.dirname(item)
        if folder and os.path.isdir(folder):
            dirs.append(os.path.normpath(folder))
    return dirs


def infer_install_base(path):
    """从任意存档路径向上推断 Steam 游戏安装目录（.../steamapps/common/<游戏>）。"""
    current = os.path.normpath(path or "")
    child = current
    while current and current != os.path.dirname(current):
        if (
            os.path.basename(current).lower() == "common"
            and os.path.basename(os.path.dirname(current)).lower() == "steamapps"
            and os.path.isdir(child)
        ):
            return child
        child = current
        current = os.path.dirname(current)
    return ""


def detect_save_paths(game_name="", appid="", install_path="", hint_path=""):
    """自动探测存档目录。

    优先按 AppID 精确匹配清单；否则用游戏名（先匹配本机 Steam 库，再匹配清单）。
    返回 (candidates, matched_name, note)，candidates 为 [{"path": ..., "tag": ...}]。
    """
    if not os.path.isfile(MANIFEST_FILE):
        return [], "", "未找到路径库 manifest.yaml，请先到【数据库与云同步】更新数据库。"

    appid = str(appid or "").strip()
    target_norm = _manifest_normalize(game_name)
    base_from_hint = infer_install_base(hint_path) if hint_path else ""

    try:
        installed_games = scan_installed_steam_games()
    except Exception:
        installed_games = []

    matched_installed = None
    for game in installed_games:
        if appid and game["appid"] == appid:
            matched_installed = game
            break
        if target_norm and _manifest_normalize(game["name"]) == target_norm:
            matched_installed = game
            break
    if not matched_installed and target_norm:
        for game in installed_games:
            name_norm = _manifest_normalize(game["name"])
            if name_norm and (name_norm in target_norm or target_norm in name_norm):
                matched_installed = game
                break

    if matched_installed:
        appid = appid or matched_installed["appid"]
        if not install_path:
            install_path = matched_installed.get("install_path") or ""

    appid_match = exact_match = contains_match = None
    for name, steam_id, install_dirs, files in _iter_manifest_entries():
        if appid and steam_id == appid and appid_match is None:
            appid_match = (name, steam_id, install_dirs, files)
        if target_norm:
            name_norm = _manifest_normalize(name)
            if name_norm == target_norm and exact_match is None:
                exact_match = (name, steam_id, install_dirs, files)
            elif (
                contains_match is None
                and name_norm
                and (target_norm in name_norm or name_norm in target_norm)
            ):
                contains_match = (name, steam_id, install_dirs, files)
        if appid and not target_norm and appid_match:
            break

    entry = appid_match or exact_match or contains_match
    if not entry and base_from_hint:
        base_norm = _manifest_normalize(os.path.basename(base_from_hint))
        for name, steam_id, install_dirs, files in _iter_manifest_entries():
            if any(_manifest_normalize(folder) == base_norm for folder in install_dirs):
                entry = (name, steam_id, install_dirs, files)
                break
    if not entry:
        hint = appid or game_name
        return (
            [],
            "",
            f"路径库中没有找到与「{hint}」对应的条目，可能尚未收录，请手动浏览选择目录。",
        )

    matched_name, chosen_appid, install_dirs, files = entry
    notes = []

    base_dir = install_path if install_path and os.path.isdir(install_path) else ""
    if not base_dir:
        base_dir = base_from_hint
    if not base_dir and chosen_appid:
        try:
            base_dir = find_game_install_path_smart(chosen_appid)
        except Exception:
            base_dir = ""
    if not base_dir:
        for library in get_all_steam_library_dirs():
            for folder_name in install_dirs:
                candidate = os.path.join(library, "steamapps", "common", folder_name)
                if os.path.isdir(candidate):
                    base_dir = os.path.normpath(candidate)
                    break
            if base_dir:
                break

    steam_info = get_current_steam_user()
    steam_root = (steam_info.get("steam_path") if steam_info else "") or get_steam_install_path()

    save_candidates, other_candidates, fallback_candidates = [], [], []
    skipped_placeholders = set()
    seen = set()

    def add_candidate(folder, tag, bucket):
        key = os.path.normcase(os.path.normpath(folder))
        if key in seen:
            return
        seen.add(key)
        bucket.append({"path": os.path.normpath(folder), "tag": tag})

    for raw_path, tags, when_os, when_store in files:
        if when_os and "windows" not in when_os:
            continue
        if when_store and "steam" not in when_store:
            continue
        if "save" in tags:
            tag = "save"
        elif not tags or "config" not in tags:
            tag = "save"
        else:
            tag = "config"

        resolved = _manifest_expand_path(raw_path, base_dir, steam_root, steam_info)
        leftover = re.search(r"<[A-Za-z]+>", resolved)
        if leftover:
            skipped_placeholders.add(leftover.group(0))
            continue

        existing = _existing_dirs_for_pattern(resolved)
        for folder in existing:
            add_candidate(folder, tag, save_candidates if tag == "save" else other_candidates)

        if not existing and tag == "save":
            guess = re.sub(r"[/\\][^/\\]*[*?\[].*$", "", resolved)
            if guess and guess != resolved:
                fallback_candidates.append({"path": os.path.normpath(guess), "tag": "save"})
            elif not any(ch in resolved for ch in "*?["):
                fallback_candidates.append({"path": resolved, "tag": "save"})

    candidates = save_candidates or other_candidates or fallback_candidates
    if not candidates:
        detail = ""
        if skipped_placeholders:
            detail = f"（无法解析占位符：{'、'.join(sorted(skipped_placeholders))}）"
        return [], matched_name, f"清单中该游戏只有注册表或特殊位置存档，未能定位到文件目录{detail}。"

    if save_candidates:
        notes.append(f"已在清单条目「{matched_name}」中匹配到 {len(save_candidates)} 个存档目录。")
    else:
        notes.append(f"匹配到清单条目「{matched_name}」，但存档目录尚未生成，已给出推断位置。")
    if not base_dir and any("<base>" in raw for raw, *_ in files):
        notes.append("未找到游戏安装目录，涉及 <base> 的路径已跳过，可先通过【识别本机游戏】定位安装目录。")
    return candidates, matched_name, "\n".join(notes)

# ---------------------------------------------------------------------------
# 全盘扫描：Steam 库 + 系统标准存档位置 + 自定义游戏库目录
# ---------------------------------------------------------------------------

def _scan_match_dirs(resolved):
    """扫描用严格匹配：只有最后一段是通配符（如 *.sav）时才回退到所在目录。"""
    has_magic = any(ch in resolved for ch in "*?[")
    if not has_magic:
        if os.path.exists(resolved):
            folder = resolved if os.path.isdir(resolved) else os.path.dirname(resolved)
            return [os.path.normpath(folder)] if folder else []
        return []

    matches = glob.glob(resolved)
    if not matches:
        parent, last = os.path.split(resolved)
        if (
            any(ch in last for ch in "*?[")
            and not any(ch in parent for ch in "*?[")
            and os.path.isdir(parent)
        ):
            matches = [parent]

    dirs = []
    for item in matches:
        folder = item if os.path.isdir(item) else os.path.dirname(item)
        if folder and os.path.isdir(folder):
            dirs.append(os.path.normpath(folder))
    return dirs


def _scan_generic_dirs():
    home = os.path.normcase(os.path.expanduser("~"))
    windir = os.path.normcase(os.environ.get("WINDIR", "C:\\Windows"))
    generic = {
        home,
        os.path.normcase(os.path.dirname(home)),
        os.path.normcase(os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))),
        os.path.normcase(os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))),
        os.path.normcase(os.path.join(home, "AppData", "LocalLow")),
        os.path.normcase(os.path.join(home, "Documents")),
        os.path.normcase(os.path.join(home, "Saved Games")),
        windir,
        os.path.normcase(os.path.join(windir, "System32")),
        os.path.normcase(os.environ.get("PUBLIC", "C:\\Users\\Public")),
        os.path.normcase(os.environ.get("PROGRAMDATA", "C:\\ProgramData")),
    }
    generic.discard("")
    return generic


def _scan_dir_is_generic(folder, generic):
    norm = os.path.normcase(os.path.normpath(folder))
    _, tail = os.path.splitdrive(norm)
    if not tail.strip("\\/"):
        return True
    return norm in generic


def scan_save_games(extra_roots=None, progress=None, should_stop=None):
    """扫描本机所有游戏的存档目录。

    覆盖：Steam 已安装游戏、系统标准位置（AppData/Documents/Saved Games 等），
    以及 extra_roots 中每个目录的直接子目录（视作非 Steam 游戏安装目录）。
    返回 [{"name":..., "appid":..., "paths":[...]}]，按名称排序。
    """
    if not os.path.isfile(MANIFEST_FILE):
        return []

    steam_info = get_current_steam_user()
    steam_root = (steam_info.get("steam_path") if steam_info else "") or get_steam_install_path()
    try:
        installed = scan_installed_steam_games()
    except Exception:
        installed = []
    steam_bases = {
        game["appid"]: game["install_path"]
        for game in installed
        if game.get("install_path")
    }

    root_children = []
    scan_roots = list(extra_roots or [])
    for library in get_all_steam_library_dirs():
        common = os.path.join(library, "steamapps", "common")
        if os.path.isdir(common):
            scan_roots.append(common)
    for root in scan_roots:
        root = os.path.normpath(root)
        if not os.path.isdir(root):
            continue
        try:
            children = {
                name.lower(): os.path.join(root, name)
                for name in os.listdir(root)
                if os.path.isdir(os.path.join(root, name))
            }
        except Exception:
            continue
        if children:
            root_children.append(children)

    generic = _scan_generic_dirs()
    results = {}
    entries = list(_iter_manifest_entries())
    total = len(entries)

    for index, (name, steam_id, install_dirs, files) in enumerate(entries):
        if should_stop and index % 500 == 0 and should_stop():
            break
        if progress and index % 2000 == 0:
            progress(index, total, len(results))

        for raw_path, tags, when_os, _when_store in files:
            if when_os and "windows" not in when_os:
                continue
            if tags and "save" not in tags:
                continue
            if "**" in raw_path:
                continue

            if "<base>" in raw_path:
                bases = []
                if steam_id and steam_id in steam_bases:
                    bases.append(steam_bases[steam_id])
                for children in root_children:
                    for folder_name in install_dirs or [name]:
                        hit = children.get(folder_name.lower())
                        if hit:
                            bases.append(hit)
                if not bases:
                    continue
            else:
                bases = [""]

            for base in bases:
                resolved = _manifest_expand_path(raw_path, base, steam_root, steam_info)
                if re.search(r"<[A-Za-z]+>", resolved):
                    continue
                for folder in _scan_match_dirs(resolved):
                    if _scan_dir_is_generic(folder, generic):
                        continue
                    slot = results.setdefault(
                        name, {"name": name, "appid": steam_id or "", "paths": set()}
                    )
                    slot["paths"].add(folder)

    output = []
    for name, slot in results.items():
        ordered = sorted(slot["paths"], key=lambda p: (len(p), p.lower()))
        kept = []
        for path in ordered:
            norm = os.path.normcase(path)
            if any(norm.startswith(os.path.normcase(other) + os.sep) for other in kept):
                continue
            kept.append(path)
        output.append({"name": name, "appid": slot["appid"], "paths": kept})

    output.sort(key=lambda item: item["name"].lower())
    if progress:
        progress(total, total, len(output))
    return output

# ---------------------------------------------------------------------------
# SteamID 检测与注入
# ---------------------------------------------------------------------------

STEAMID_PATTERNS = [
    (
        b"StrProperty\x00\x16\x00\x00\x00\x00\x00\x00\x00\x00\x12\x00\x00\x00",
        14,
        "standard",
    ),
    (
        b"StrProperty\x00\x04\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
        b"\x05\x00\x00\x00Non\x00",
        0,
        "empty",
    ),
]
STEAMID64_RE = re.compile(rb"(?<![0-9])(7656119[0-9]{10})(?![0-9])")


def detect_steamid_in_folder(folder_path):
    """返回 (steamid64, 类型, 文件路径)，类型为 standard/empty/regex_7656。"""
    if not folder_path or not os.path.isdir(folder_path):
        return None, None, None

    for root, _, files in os.walk(folder_path):
        for filename in files:
            file_path = os.path.join(root, filename)
            try:
                with open(file_path, "rb") as f:
                    data = f.read()
            except Exception:
                continue

            for pattern, offset, pattern_type in STEAMID_PATTERNS:
                pos = data.find(pattern)
                if pos == -1:
                    continue
                start = pos + len(pattern) + offset
                end = start + 17
                if end > len(data):
                    continue
                potential_id = data[start:end].decode("ascii", "ignore")
                if potential_id.isdigit() and len(potential_id) == 17:
                    return potential_id, pattern_type, file_path

            match = STEAMID64_RE.search(data)
            if match:
                return match.group(1).decode("ascii", "ignore"), "regex_7656", file_path

    return None, None, None


def patch_steamid_in_bytes(data, target_steam_id, source_steam_id=None):
    """把存档字节中的 SteamID64 改写为目标账号，返回 (新字节, 是否修改)。"""
    if not target_steam_id or len(target_steam_id) != 17 or not target_steam_id.isdigit():
        return data, False

    target_bytes = target_steam_id.encode("ascii")
    new_data = data
    modified = False

    for pattern, offset, _ in STEAMID_PATTERNS:
        search_from = 0
        while True:
            pos = new_data.find(pattern, search_from)
            if pos == -1:
                break
            start = pos + len(pattern) + offset
            end = start + 17
            if end <= len(new_data):
                potential_id = new_data[start:end].decode("ascii", "ignore")
                if potential_id.isdigit() and len(potential_id) == 17:
                    if new_data[start:end] != target_bytes:
                        new_data = new_data[:start] + target_bytes + new_data[end:]
                        modified = True
            search_from = pos + len(pattern)

    if source_steam_id and len(source_steam_id) == 17 and source_steam_id.isdigit():
        source_bytes = source_steam_id.encode("ascii")
        if source_bytes in new_data and source_bytes != target_bytes:
            new_data = new_data.replace(source_bytes, target_bytes)
            modified = True

    def _replace_match(match):
        nonlocal modified
        if match.group(1) != target_bytes:
            modified = True
        return target_bytes

    new_data = STEAMID64_RE.sub(_replace_match, new_data)
    return new_data, modified


# ---------------------------------------------------------------------------
# WebDAV 客户端
# ---------------------------------------------------------------------------

class MiniWebDAV:
    """精简 WebDAV 客户端：PROPFIND / MKCOL / PUT / GET。"""

    def __init__(self, url, username, password):
        self.user = username
        self.password = password
        self.scheme, self.netloc, self.target_segments = self._parse_and_normalize_url(url)
        self.base_url = f"{self.scheme}://{self.netloc}"

    @property
    def url(self):
        return self.base_url + "/" + "/".join(
            urllib.parse.quote(seg, safe="") for seg in self.target_segments
        ) + "/"

    @staticmethod
    def _parse_and_normalize_url(raw_url):
        raw_url = (raw_url or "").strip()
        if not re.match(r"^https?://", raw_url, re.IGNORECASE):
            raw_url = "https://" + raw_url
        parsed = urllib.parse.urlparse(raw_url)
        segments = [
            urllib.parse.unquote(seg) for seg in parsed.path.split("/") if seg.strip()
        ]
        if len(segments) <= 1:
            segments.append(DEFAULT_WEBDAV_SUBDIR)
        return parsed.scheme.lower(), parsed.netloc, segments

    def _build_path(self, segments, trailing_slash=False):
        path = "/" + "/".join(urllib.parse.quote(seg, safe="") for seg in segments)
        if trailing_slash:
            path += "/"
        return path

    def _get_headers(self, extra=None):
        token = base64.b64encode(
            f"{self.user}:{self.password}".encode("utf-8")
        ).decode("ascii")
        headers = {
            "Authorization": f"Basic {token}",
            "User-Agent": "JinliSave-WebDAV/1.0",
        }
        if extra:
            headers.update(extra)
        return headers

    def _connection(self):
        if self.scheme == "https":
            return http.client.HTTPSConnection(
                self.netloc, timeout=90, context=ssl.create_default_context()
            )
        return http.client.HTTPConnection(self.netloc, timeout=90)

    def _propfind_exists(self, segments, depth="0"):
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>'
        ).encode("utf-8")
        headers = self._get_headers(
            {
                "Depth": depth,
                "Content-Type": "application/xml; charset=utf-8",
                "Content-Length": str(len(body)),
            }
        )
        conn = None
        try:
            conn = self._connection()
            conn.request("PROPFIND", self._build_path(segments, True), body=body, headers=headers)
            resp = conn.getresponse()
            text = resp.read().decode("utf-8", "ignore")
            return resp.status in (200, 207), text
        except Exception:
            return False, ""
        finally:
            if conn:
                conn.close()

    def _mkcol_single(self, segments):
        conn = None
        try:
            conn = self._connection()
            conn.request("MKCOL", self._build_path(segments, True), headers=self._get_headers())
            resp = conn.getresponse()
            resp.read()
            return resp.status in (200, 201, 204, 405)
        except Exception:
            return False
        finally:
            if conn:
                conn.close()

    def ensure_remote_ancestors(self, extra_sub_segments=None):
        full_segments = list(self.target_segments)
        if extra_sub_segments:
            full_segments.extend(extra_sub_segments)
        missing_stack = []
        current = list(full_segments)
        while current:
            exists, _ = self._propfind_exists(current, depth="0")
            if exists:
                break
            missing_stack.append(list(current))
            current.pop()
        for segs in reversed(missing_stack):
            self._mkcol_single(segs)
        return full_segments

    def test_connection(self):
        self.ensure_remote_ancestors()
        exists, _ = self._propfind_exists(self.target_segments, depth="0")
        return exists

    def list_files(self):
        self.ensure_remote_ancestors()
        exists, raw_xml = self._propfind_exists(self.target_segments, depth="1")
        if not exists or not raw_xml:
            return []
        try:
            tree = ET.fromstring(raw_xml)
        except Exception:
            return []
        files = []
        for response in tree.findall(".//{DAV:}response"):
            href_elem = response.find("{DAV:}href")
            if href_elem is None or not href_elem.text:
                continue
            href = href_elem.text
            filename = urllib.parse.unquote(href.rstrip("/").split("/")[-1])
            propstat = response.find("{DAV:}propstat")
            if propstat is not None:
                prop = propstat.find("{DAV:}prop")
                if prop is not None and prop.find("{DAV:}resourcetype/{DAV:}collection") is not None:
                    continue
            if filename:
                files.append(filename)
        return files

    def upload_file_with_progress(self, local_path, remote_name, progress_callback=None):
        full_segments = self.ensure_remote_ancestors()
        safe_remote_name = re.sub(r'[\\/:*?"<>|]+', "_", remote_name)
        target_path = self._build_path(full_segments, True) + urllib.parse.quote(
            safe_remote_name, safe=""
        )
        total_size = os.path.getsize(local_path)
        headers = self._get_headers(
            {
                "Content-Type": "application/octet-stream",
                "Content-Length": str(total_size),
            }
        )
        conn = None
        try:
            conn = self._connection()
            conn.putrequest("PUT", target_path)
            for key, value in headers.items():
                conn.putheader(key, value)
            conn.endheaders()
            sent = 0
            chunk_size = 32768
            with open(local_path, "rb") as f:
                while True:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    conn.send(chunk)
                    sent += len(chunk)
                    if progress_callback:
                        progress_callback(sent, max(1, total_size))
            resp = conn.getresponse()
            resp.read()
            if resp.status not in (200, 201, 204):
                raise RuntimeError(f"WebDAV 上传失败：HTTP {resp.status} {resp.reason}")
            return True
        finally:
            if conn:
                conn.close()

    def download_file(self, remote_name, local_path):
        path = self._build_path(self.target_segments, True) + urllib.parse.quote(
            remote_name, safe=""
        )
        conn = None
        try:
            conn = self._connection()
            conn.request("GET", path, headers=self._get_headers())
            resp = conn.getresponse()
            if resp.status != 200:
                raise RuntimeError(f"WebDAV 下载失败：HTTP {resp.status} {resp.reason}")
            with open(local_path, "wb") as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
            return True
        finally:
            if conn:
                conn.close()


class Yun139Error(Exception):
    pass


class Yun139Client:
    """中国移动云盘（139 个人云）原生客户端。

    使用浏览器登录 yun.139.com 后获取的 Authorization 令牌，
    实现列目录、创建文件夹、上传、下载，不依赖 WebDAV 中转。
    """

    BASE_URL = "https://yun.139.com"
    ROUTE_URL = "https://user-njs.yun.139.com/user/route/qryRoutePolicy"
    ROOT_ID = "/"

    def __init__(self, authorization, root_folder="GameSaveManager"):
        auth = (authorization or "").strip()
        if auth.lower().startswith("basic "):
            auth = auth[6:].strip()
        if not auth:
            raise Yun139Error("请填写移动云盘 Authorization 令牌")
        self.authorization = auth
        self.root_folder = (root_folder or "GameSaveManager").strip()
        self.account = self._parse_account(auth)
        self._root_id = None
        self._personal_host = None
        self._maybe_refresh_token()

    @staticmethod
    def _b64decode(text):
        return base64.b64decode(text + "=" * (-len(text) % 4))

    @classmethod
    def _parse_account(cls, auth):
        try:
            decoded = cls._b64decode(auth).decode("utf-8", "ignore")
        except Exception as exc:
            raise Yun139Error("Authorization 不是有效的 Base64 字符串") from exc
        parts = decoded.split(":")
        if len(parts) < 3 or not parts[1]:
            raise Yun139Error(
                "Authorization 格式不正确，请从浏览器请求头中复制 Basic 后面的完整字符串"
            )
        return parts[1]

    @staticmethod
    def _md5(text):
        return hashlib.md5(text.encode("utf-8")).hexdigest()

    def _sign(self, body, ts, rand_str):
        # 对齐 OpenList / 官方网页的签名算法
        encoded = urllib.parse.quote_plus(body)
        encoded = encoded.replace("+", "%20")
        encoded = encoded.replace("%21", "!")
        encoded = encoded.replace("%27", "'")
        encoded = encoded.replace("%28", "(")
        encoded = encoded.replace("%29", ")")
        encoded = encoded.replace("%2A", "*")
        sorted_chars = "".join(sorted(encoded))
        b64_body = base64.b64encode(sorted_chars.encode("utf-8")).decode("ascii")
        combined = self._md5(b64_body) + self._md5(ts + ":" + rand_str)
        return self._md5(combined).upper()

    def _maybe_refresh_token(self):
        """令牌剩余不足 15 天时尝试自动续期；失败不影响后续调用。"""
        try:
            decoded = self._b64decode(self.authorization).decode("utf-8", "ignore")
            parts = decoded.split(":")
            if len(parts) < 3:
                return
            token_parts = parts[2].split("|")
            if len(token_parts) < 4:
                return
            expire_ms = int(token_parts[3])
            if expire_ms - int(time.time() * 1000) > 15 * 24 * 3600 * 1000:
                return
            xml_body = (
                "<root><token>"
                + parts[2]
                + "</token><account>"
                + parts[1]
                + "</account><clienttype>656</clienttype></root>"
            )
            request = urllib.request.Request(
                "https://aas.caiyun.feixin.10086.cn:443/tellin/authTokenRefresh.do",
                data=xml_body.encode("utf-8"),
                headers={"Content-Type": "application/xml"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read()
            root = ET.fromstring(raw)
            if root.findtext("return") == "0" and root.findtext("token"):
                new_token = root.findtext("token")
                new_auth = base64.b64encode(
                    f"{parts[0]}:{parts[1]}:{new_token}".encode("utf-8")
                ).decode("ascii")
                self.authorization = new_auth
        except Exception:
            pass

    def _headers(self, personal):
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json;charset=UTF-8",
            "Authorization": "Basic " + self.authorization,
            "Origin": "https://yun.139.com",
            "Referer": "https://yun.139.com/w/",
            "x-DeviceInfo": "||9|7.14.0|chrome|120.0.0.0|||windows 10||zh-CN|||",
            "x-huawei-channelSrc": "10000034",
            "x-inner-ntwk": "2",
            "x-m4c-caller": "PC",
            "x-m4c-src": "10002",
            "x-SvcType": "1",
        }
        if personal:
            headers.update(
                {
                    "Caller": "web",
                    "Cms-Device": "default",
                    "Mcloud-Channel": "1000101",
                    "Mcloud-Client": "10701",
                    "Mcloud-Route": "001",
                    "Mcloud-Version": "7.14.0",
                    "X-Yun-Api-Version": "v1",
                    "X-Yun-App-Channel": "10000034",
                    "X-Yun-Channel-Source": "10000034",
                    "X-Yun-Client-Info": "||9|7.14.0|chrome|120.0.0.0|||windows 10||zh-CN|||dW5kZWZpbmVk||",
                    "X-Yun-Module-Type": "100",
                    "X-Yun-Svc-Type": "1",
                }
            )
        else:
            headers.update(
                {
                    "CMS-DEVICE": "default",
                    "mcloud-channel": "1000101",
                    "mcloud-client": "10701",
                    "mcloud-version": "7.14.0",
                    "Inner-Hcy-Router-Https": "1",
                }
            )
        return headers

    def _ensure_host(self):
        """查询个人云服务路由，新版接口必须访问动态分配的服务域名。"""
        if self._personal_host:
            return self._personal_host
        payload = {
            "userInfo": {"userType": 1, "accountType": 1, "accountName": self.account},
            "modAddrType": 1,
        }
        data = self._post(self.ROUTE_URL, payload, personal=False)
        for policy in (data.get("data") or {}).get("routePolicyList") or []:
            if policy.get("modName") == "personal" and policy.get("httpsUrl"):
                self._personal_host = policy["httpsUrl"].rstrip("/")
                break
        if not self._personal_host:
            raise Yun139Error("无法获取移动云盘个人云服务地址，请检查令牌是否有效")
        return self._personal_host

    def _post(self, path, payload, personal=False, timeout=60):
        if path.startswith("http://") or path.startswith("https://"):
            url = path
        elif personal:
            url = self._ensure_host() + path
        else:
            url = self.BASE_URL + path

        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        rand_str = "".join(
            secrets.choice(string.ascii_letters + string.digits) for _ in range(16)
        )
        sign = self._sign(body, ts, rand_str)
        headers = self._headers(personal)
        headers["mcloud-sign" if not personal else "Mcloud-Sign"] = (
            f"{ts},{rand_str},{sign}"
        )
        request = urllib.request.Request(
            url,
            data=body.encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "ignore")[:500]
            raise Yun139Error(f"移动云盘接口 HTTP {exc.code}：{detail}") from exc
        except urllib.error.URLError as exc:
            raise Yun139Error(f"无法连接移动云盘：{exc.reason}") from exc

        try:
            data = json.loads(raw.decode("utf-8", "ignore"))
        except Exception as exc:
            raise Yun139Error(f"移动云盘返回内容异常：{raw[:200]!r}") from exc
        if not data.get("success"):
            message = data.get("message") or data.get("code") or "未知错误"
            raise Yun139Error(f"移动云盘接口失败：{message}")
        return data

    def _common_account(self):
        return {"account": self.account, "accountType": 1}

    def _list_folder(self, folder_id):
        items = []
        cursor = ""
        while True:
            payload = {
                "imageThumbnailStyleList": ["Small", "Large"],
                "orderBy": "updated_at",
                "orderDirection": "DESC",
                "pageInfo": {"pageCursor": cursor, "pageSize": 100},
                "parentFileId": folder_id,
            }
            data = self._post("/file/list", payload, personal=True)
            result = data.get("data") or {}
            for item in result.get("items") or []:
                is_folder = item.get("type") == "folder"
                items.append(
                    {
                        "id": item.get("fileId", ""),
                        "name": item.get("name", ""),
                        "type": "folder" if is_folder else "file",
                        "size": 0 if is_folder else int(item.get("size") or 0),
                    }
                )
            cursor = result.get("nextPageCursor") or ""
            if not cursor:
                break
        return items

    def ensure_remote_ancestors(self):
        if self._root_id:
            return self._root_id
        if self.root_folder in ("", "/", "root"):
            self._root_id = self.ROOT_ID
            return self._root_id

        for item in self._list_folder(self.ROOT_ID):
            if item["type"] == "folder" and item["name"] == self.root_folder:
                self._root_id = item["id"]
                return self._root_id

        payload = {
            "parentFileId": self.ROOT_ID,
            "name": self.root_folder,
            "description": "",
            "type": "folder",
            "fileRenameMode": "force_rename",
        }
        self._post("/file/create", payload, personal=True)
        for item in self._list_folder(self.ROOT_ID):
            if item["type"] == "folder" and item["name"] == self.root_folder:
                self._root_id = item["id"]
                return self._root_id
        raise Yun139Error(f"云端文件夹创建失败：{self.root_folder}")

    def list_files(self):
        folder_id = self.ensure_remote_ancestors()
        return [
            item["name"]
            for item in self._list_folder(folder_id)
            if item["type"] == "file"
        ]

    @staticmethod
    def _part_size(total_size):
        if total_size // (1024 ** 3) > 30:
            return 512 * 1024 * 1024
        return 100 * 1024 * 1024

    @staticmethod
    def _sha256_file(path):
        digest = hashlib.sha256()
        with open(path, "rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _put_part(self, upload_url, local_path, offset, length):
        parts = urllib.parse.urlsplit(upload_url)
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=300)
        else:
            conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=300)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        try:
            conn.putrequest("PUT", target, skip_accept_encoding=True)
            conn.putheader("Content-Type", "application/octet-stream")
            conn.putheader("Origin", "https://yun.139.com")
            conn.putheader("Referer", "https://yun.139.com/")
            conn.putheader("Content-Length", str(length))
            conn.endheaders()
            with open(local_path, "rb") as source:
                source.seek(offset)
                remaining = length
                while remaining > 0:
                    chunk = source.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise Yun139Error("读取本地文件失败")
                    conn.send(chunk)
                    remaining -= len(chunk)
            response = conn.getresponse()
            raw = response.read()
            status = response.status
        finally:
            conn.close()
        if status not in (200, 201):
            detail = raw[:200].decode("utf-8", "ignore")
            raise Yun139Error(f"上传分片失败 HTTP {status}：{detail}")

    def upload_file_with_progress(self, local_path, remote_name, progress_callback=None):
        folder_id = self.ensure_remote_ancestors()
        file_name = os.path.basename(remote_name)
        total_size = os.path.getsize(local_path)
        if total_size <= 0:
            raise Yun139Error("不能上传空文件")

        content_hash = self._sha256_file(local_path)
        part_size = self._part_size(total_size)
        part_count = max(1, (total_size + part_size - 1) // part_size)
        parts = []
        for index in range(part_count):
            offset = index * part_size
            parts.append(
                {
                    "partNumber": index + 1,
                    "partSize": min(part_size, total_size - offset),
                    "parallelHashCtx": {"partOffset": offset},
                }
            )

        payload = {
            "contentHash": content_hash,
            "contentHashAlgorithm": "SHA256",
            "contentType": "application/octet-stream",
            "parallelUpload": False,
            "partInfos": parts,
            "size": total_size,
            "parentFileId": folder_id,
            "name": file_name,
            "type": "file",
            "fileRenameMode": "auto_rename",
        }
        data = self._post("/file/create", payload, personal=True, timeout=180)
        result = data.get("data") or {}
        if result.get("exist"):
            if progress_callback:
                progress_callback(total_size, total_size)
            return True

        file_id = result.get("fileId") or ""
        upload_id = result.get("uploadId") or ""
        upload_urls = {
            int(info.get("partNumber")): info.get("uploadUrl")
            for info in result.get("partInfos") or []
            if info.get("uploadUrl")
        }
        if upload_urls:
            uploaded = 0
            for batch_start in range(0, len(parts), 100):
                batch = parts[batch_start : batch_start + 100]
                mapping = upload_urls if batch_start == 0 else {}
                if not mapping or any(
                    part["partNumber"] not in mapping for part in batch
                ):
                    url_data = self._post(
                        "/file/getUploadUrl",
                        {
                            "fileId": file_id,
                            "uploadId": upload_id,
                            "partInfos": batch,
                            "commonAccountInfo": self._common_account(),
                        },
                        personal=True,
                    )
                    mapping = {
                        int(info.get("partNumber")): info.get("uploadUrl")
                        for info in (url_data.get("data") or {}).get("partInfos") or []
                        if info.get("uploadUrl")
                    }
                for part in batch:
                    upload_url = mapping.get(part["partNumber"])
                    if not upload_url:
                        raise Yun139Error("移动云盘未返回分片上传地址")
                    self._put_part(
                        upload_url,
                        local_path,
                        part["parallelHashCtx"]["partOffset"],
                        part["partSize"],
                    )
                    uploaded += part["partSize"]
                    if progress_callback:
                        progress_callback(min(uploaded, total_size), total_size)

            self._post(
                "/file/complete",
                {
                    "contentHash": content_hash,
                    "contentHashAlgorithm": "SHA256",
                    "fileId": file_id,
                    "uploadId": upload_id,
                },
                personal=True,
                timeout=120,
            )
        elif progress_callback:
            progress_callback(total_size, total_size)
        return True

    def download_file(self, remote_name, local_path):
        folder_id = self.ensure_remote_ancestors()
        target = None
        for item in self._list_folder(folder_id):
            if item["type"] == "file" and item["name"] == remote_name:
                target = item
                break
        if not target:
            raise Yun139Error(f"云端未找到文件：{remote_name}")
        data = self._post(
            "/file/getDownloadUrl", {"fileId": target["id"]}, personal=True
        )
        info = data.get("data") or {}
        download_url = ""
        if info.get("cdnSwitch") and info.get("cdnUrl"):
            download_url = info["cdnUrl"]
        else:
            download_url = info.get("url") or info.get("cdnUrl") or ""
        if not download_url:
            raise Yun139Error("移动云盘未返回下载地址")
        try:
            with urllib.request.urlopen(download_url, timeout=120) as response:
                with open(local_path, "wb") as output:
                    shutil.copyfileobj(response, output, 1024 * 1024)
        except urllib.error.URLError as exc:
            raise Yun139Error(f"下载文件失败：{exc.reason}") from exc
        return True

    def test_connection(self):
        self._ensure_host()
        self.ensure_remote_ancestors()
        return True


def safe_extract_zip(zip_path, target_dir):
    """解压 zip，并阻止 ../ 路径穿越。"""
    target_abs = os.path.abspath(target_dir)
    os.makedirs(target_abs, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = os.path.abspath(os.path.join(target_abs, member.filename))
            try:
                if os.path.commonpath([target_abs, member_path]) != target_abs:
                    continue
            except ValueError:
                continue
            zf.extract(member, target_abs)


# ---------------------------------------------------------------------------
# 后台任务
# ---------------------------------------------------------------------------

class DownloadManifestWorker(QThread):
    finished_signal = Signal(bool, str)

    def run(self):
        try:
            request = urllib.request.Request(MANIFEST_URL, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=45) as response:
                data = response.read()
            if len(data) < 1024 * 1024:
                raise RuntimeError("下载内容异常，可能不是有效的 manifest.yaml")
            tmp_path = MANIFEST_FILE + ".tmp"
            with open(tmp_path, "wb") as f:
                f.write(data)
            os.replace(tmp_path, MANIFEST_FILE)
            self.finished_signal.emit(
                True, f"数据库更新完成，已保存 {len(data) / 1024 / 1024:.1f} MB。"
            )
        except Exception as exc:
            self.finished_signal.emit(False, f"更新失败：{exc}")


class WebDAVUploadWorker(QThread):
    progress_signal = Signal(int, str)
    finished_signal = Signal(bool, str, str)

    def __init__(self, client, src_folder, current_game, custom_save_name):
        super().__init__()
        self.client = client
        self.src_folder = src_folder
        self.current_game = current_game
        self.custom_save_name = custom_save_name

    def run(self):
        time_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_game = re.sub(r'[\\/:*?"<>|]+', "_", self.current_game or "Game")
        safe_name = re.sub(r'[\\/:*?"<>|]+', "_", self.custom_save_name or "Save")
        zip_name = f"{safe_game}_{safe_name}_{time_tag}.zip"
        local_zip = os.path.join(DATA_DIR, zip_name)
        try:
            self.progress_signal.emit(2, "正在扫描本地存档文件列表...")
            all_files = []
            for root, _, files in os.walk(self.src_folder):
                for filename in files:
                    all_files.append(os.path.join(root, filename))
            total_size = sum(os.path.getsize(p) for p in all_files) or 1

            self.progress_signal.emit(5, "正在打包本地存档文件...")
            packed = 0
            with zipfile.ZipFile(local_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                for file_path in all_files:
                    zf.write(file_path, os.path.relpath(file_path, self.src_folder))
                    packed += os.path.getsize(file_path)
                    self.progress_signal.emit(
                        min(45, 5 + int(packed / total_size * 40)),
                        f"正在打包 {packed / 1024 / 1024:.1f} MB...",
                    )

            self.progress_signal.emit(50, "正在连接云盘服务...")
            client = self.client
            client.ensure_remote_ancestors()

            def on_chunk(sent, total):
                percent = 55 + int(sent / max(1, total) * 44)
                self.progress_signal.emit(
                    min(99, percent),
                    f"正在上传 {sent / 1024 / 1024:.1f} / {total / 1024 / 1024:.1f} MB...",
                )

            client.upload_file_with_progress(local_zip, zip_name, on_chunk)
            self.progress_signal.emit(100, "云端备份完成！")
            self.finished_signal.emit(
                True,
                "云端备份成功",
                f"已上传至云端：\n{zip_name}",
            )
        except Exception as exc:
            self.finished_signal.emit(False, "云端备份失败", f"上传过程中发生错误：\n{exc}")
        finally:
            try:
                if os.path.exists(local_zip):
                    os.remove(local_zip)
            except Exception:
                pass
