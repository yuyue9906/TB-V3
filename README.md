# TB-V3 Teambition 自动化助手

TB-V3 是一个基于 Python、PySide6 和 Playwright 的 Windows 桌面工具，用于自动处理 Teambition 项目的文件下载、资料上传和软件变更流程。程序提供图形界面，并通过浏览器完成网页操作。

## 功能

- **自动下载**：选择任务日期和本地保存目录，执行项目文件下载并查看任务结果。
- **资料上传**：拖入文件或文件夹，填写审核人和实际工时后批量处理上传任务。
- **软件变更**：填写项目、变更标题及相关人员信息，执行软件变更流程；也可以上传变更文件并关联对应任务。
- **本地配置**：保存下载目录、常用填写项等设置，减少重复输入。
- **版本更新**：检查可用版本，并在界面中下载和安装更新。

## 环境要求

- Windows
- Python 3 和 pip
- 可访问 Teambition 的网络环境

## 安装与运行

在项目根目录（`TB-V3`）打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m playwright install chromium
python main.py
```

首次运行时，程序会根据 `config/config.example.yaml` 自动创建本地配置文件 `config/config.yaml`。在界面中完成登录后，选择需要的工作模式并按提示填写信息。下载目录、审核人等设置可以在界面中修改。

## 构建 Windows 程序

在项目根目录运行：

```powershell
.\build_lite.ps1
```

脚本会安装打包依赖、准备 Playwright Chromium，并使用 PyInstaller 生成 Windows 程序及更新压缩包。构建产物写入 `dist` 目录。

## 目录说明

| 路径 | 说明 |
| --- | --- |
| `main.py` | 程序入口和主窗口 |
| `gui/` | 下载、上传、软件变更等界面与工作线程 |
| `utils/` | 文件处理、日志、浏览器运行环境及后端通信等工具 |
| `config/config.example.yaml` | 不含用户数据的配置模板 |
| `docs/` | 遥测和隐私说明 |
| `tests/` | 项目测试代码 |
| `build_lite.ps1` | Windows 轻量打包脚本 |

## 配置与隐私

真实配置、浏览器登录状态及运行数据保存在本地。请勿将个人账号信息、登录凭据或实际业务文件提交到代码仓库。

使用情况遥测默认关闭；是否启用由用户在首次使用时选择。拒绝或撤回遥测授权不会影响下载、上传和软件变更等核心功能。详细说明见 [`docs/privacy-notice.md`](docs/privacy-notice.md) 和 [`docs/telemetry.md`](docs/telemetry.md)。

## 使用提示

- 自动化操作依赖 Teambition 网页及账号权限；页面调整或权限变化可能影响流程。
- 上传或变更前，请核对项目号、版本号、审核人和待处理文件。
- 运行日志可用于定位单个任务的处理进度和错误信息。
