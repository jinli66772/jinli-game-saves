# 槿篱存档

🌿 一款 Windows 游戏存档管理工具：备份、替换、云同步、自动探测存档路径，界面与 [槿篱游戏库](https://game.jinlizhijia.top/games) 统一风格。

项目地址：https://github.com/jinli66772/jinli-save

基于 Python 3 + PySide6 构建，免安装绿色版与安装向导两种分发方式。

## 功能特性

- **存档备份 / 替换**
  - 一键把当前游戏进度保存到本地存档库
  - 选中备份替换回游戏目录，自动完成 **SteamID 注入**
  - 替换前自动备份原存档到 `替换备份`，可随时回滚
  - 目标账号目录为空时自动完整恢复；0 个文件可替换时明确提示
- **存档路径自动探测**
  - 单游戏探测：按游戏名或 Steam AppID，从内置路径库（Ludusavi manifest，5 万+ 条目）匹配
  - 全盘扫描：扫描 Steam 库 + 系统标准存档位置（AppData / Documents / Saved Games 等），支持添加其他游戏安装目录，批量导入
- **云同步**
  - 移动云盘（139）原生接入：内嵌登录窗口**自动抓取 Authorization**，自动续期，分块上传 / 下载
  - WebDAV（坚果云等）可选
  - Ludusavi 全球存档路径库在线更新
- **界面**
  - 🌙 暖棕暗夜 / ☀️ 暖纸明亮双主题，琥珀橙强调色，9px 圆角
  - 左侧「槿篱游戏库」入口，点击跳转免费下载游戏

## 下载与安装

在 **Releases** 页面下载：

| 文件 | 说明 |
| --- | --- |
| `槿篱存档_Setup_v1.0.0.exe` | 安装向导，默认安装到 `D:\槿篱存档`，可选桌面/开始菜单快捷方式，自带卸载 |
| `槿篱存档_v1.0.0.zip` | 绿色版，解压后运行 `槿篱存档\槿篱存档.exe` |

> 程序未做代码签名，首次运行若出现 SmartScreen，请点击「更多信息 → 仍要运行」。

## 使用简介

1. **添加游戏**：`➕ 添加新游戏` →「识别本机游戏」或输入名称/AppID → `🔍 自动探测`
2. **批量导入**：`🗂️ 全盘扫描存档` → 开始扫描 → 勾选 → 导入选中
3. **备份**：勾选左侧账号存档目录 → 点击「保存到存档库」
4. **替换**：退出游戏 → 左侧勾选目标账号目录、右侧勾选备份 →「替换游戏中存档」
5. **云同步**：在「数据库与云同步」选择移动云盘 → `🔍 自动抓取` 完成登录 → 备份选中存档到云端

## 从源码运行

```powershell
pip install -r requirements.txt
python main.py
```

## 构建发布产物

```powershell
# 1. 构建绿色版（产物在 dist\槿篱存档）
pyinstaller --noconfirm 槿篱存档.spec

# 2. 制作安装包数据（文件位于 zip 根目录）
#    将 dist\槿篱存档\* 压缩为 payload.zip

# 3. 构建安装向导（单文件 exe）
pyinstaller --noconfirm --onefile --windowed --name 槿篱存档_Setup `
  --add-data "payload.zip;." --hidden-import win32com.client setup_installer.py

# 静默安装（可选）
槿篱存档_Setup.exe --silent "D:\槿篱存档"
```

## 目录结构

```
jinli-save/
├─ main.py              # 界面层（主窗口、扫描/登录对话框、主题）
├─ core.py              # 核心逻辑（Steam、清单解析、139/WebDAV、备份替换）
├─ setup_installer.py   # 自制安装向导（无第三方安装工具）
├─ requirements.txt
├─ 槿篱存档.spec         # 主程序 PyInstaller 配置
├─ 槿篱存档_Setup.spec   # 安装器 PyInstaller 配置
├─ assets/logo.svg
└─ 配置数据/
   ├─ manifest.yaml     # Ludusavi 游戏存档路径库
   ├─ style/            # dark.qss / light.qss
   └─ img/check_icon.svg
```

## 数据来源与声明

- 游戏存档路径数据来自 [Ludusavi Manifest](https://github.com/mtkennerly/ludusavi-manifest) / PCGamingWiki
- 移动云盘部分基于个人云网页端接口实现，属于逆向接口，官方变更可能导致失效；令牌仅保存在本机 `配置数据` 中
- 本项目仅供学习交流，请备份好重要存档后再进行替换操作

## License

暂未指定开源许可证，保留所有权利；如需引用请注明来源。
