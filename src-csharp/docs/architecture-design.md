# TBTool C# 架构设计

## 1. 目标和边界

本设计用于将现有 Python/PySide6 自动化工具重构为可维护、可测试、可正式发布的 Windows 桌面产品。Python 版本在 C# 版本完成逐项验收前继续作为行为参照，不删除、不改写。

目标运行形态：

- `TBTool.Desktop.exe`：WPF 主程序，负责交互和任务展示。
- `TBTool.Updater.exe`：独立更新进程，负责校验、备份、替换、健康检查和回滚。
- `TBTool.Server.Api`：版本、客户端、日志、心跳和统计服务。
- SQLite：客户端任务状态、设置、日志队列和更新记录。

目标框架暂定 `.NET 10 LTS`，正式实施前需用目标 Windows 10/11 镜像验证运行时和 WPF 兼容性；若客户环境不能接受 .NET 10，再评估 .NET 8 LTS。

## 2. 解决方案结构

```text
src-csharp/
  TBTool.sln
  src/
    TBTool.Desktop/          WPF、View、ViewModel、资源、Shell
    TBTool.Application/     用例、编排、端口、任务进度
    TBTool.Domain/           实体、值对象、状态机、领域错误
    TBTool.Infrastructure/  SQLite、文件、配置、HTTP、日志、安全
    TBTool.Automation/       Playwright、页面对象、选择器、诊断
    TBTool.Updater/          独立更新器可执行项目
    TBTool.Shared/           版本清单、协议 DTO、错误码、契约
  tests/
    TBTool.UnitTests/
    TBTool.IntegrationTests/
    TBTool.AutomationTests/
    TBTool.UpdaterTests/
  server/
    TBTool.Server.Api/
    TBTool.Server.Application/
    TBTool.Server.Infrastructure/
```

依赖方向：

```text
Desktop -> Application -> Domain
Desktop -> Infrastructure (仅启动组合根和显示模型所需的抽象)
Application -> Domain
Infrastructure -> Application, Domain, Shared
Automation -> Application, Domain, Shared
Updater -> Shared
Server.Api -> Server.Application -> Server.Infrastructure
```

`Domain` 不依赖 WPF、Playwright、SQLite、HTTP、Office 或具体 OCR 库。

## 3. 进程和生命周期

### 主程序

1. WPF `App` 创建 Generic Host。
2. 注册配置、日志、数据库、HTTP Client、浏览器服务和用例。
3. 创建 AppData 目录并执行 SQLite migration。
4. 恢复上次未完成任务，仅提示用户，不自动重复执行有副作用的步骤。
5. 启动版本检查和心跳，均为后台可取消任务。
6. 窗口关闭时先停止接受新任务，再取消任务，等待浏览器、下载和日志队列释放。

### 更新器

主程序只负责下载并启动更新器，不能覆盖自己的安装文件。更新器通过父进程 PID、安装目录白名单和锁文件确认目标，执行：

```text
验证清单 -> 验证包签名 -> 验证 SHA-256 -> 等待主进程退出
-> 备份当前版本 -> 暂存解压 -> 原子替换 -> 启动新版本
-> 等待健康检查 -> 成功提交 / 失败回滚
```

## 4. 任务执行模型

所有业务用例采用：

```csharp
Task<OperationResult> ExecuteAsync(Command command, CancellationToken cancellationToken)
```

进度通过 `IProgress<TaskProgress>` 或应用层事件发布，不允许 ViewModel 直接操作 Playwright、SQLite 或 Office。

任务状态采用显式状态机：

```text
Pending -> Running -> WaitingForManualReview -> Succeeded
                         |                         |
                         +-> Failed <--------------+
Running -> Cancelling -> Cancelled
```

每个副作用步骤必须记录幂等键和结果，例如：

- `ProjectVersion + DownloadStep`
- `ProjectVersion + FileName + UploadStep`
- `TaskId + StatusTransition`

## 5. 数据和安全边界

目录规则：

- 安装文件：`%ProgramFiles%\TBTool`
- 用户配置：`%AppData%\TBTool`
- 日志、截图、诊断：`%LocalAppData%\TBTool`
- 更新临时文件：`%LocalAppData%\TBTool\updates`
- SQLite：`%LocalAppData%\TBTool\tbtool.db`

Cookie、Token 和登录态不得进入普通 JSON/YAML。首选 Windows DPAPI CurrentUser；若需要跨用户/服务共享，再评估 Credential Manager。日志必须在写入本地队列和上传前脱敏。

## 6. 自动化设计

`TBTool.Automation` 内部拆分为：

- `BrowserSessionManager`：Playwright、Browser、Context、Page 生命周期。
- `TeambitionSelectors`：集中维护选择器和版本说明。
- `LoginPage`、`TaskListPage`、`ProjectFilesPage`、`TaskDetailPage`。
- `DownloadAutomation`、`UploadAutomation`、`SoftwareChangeAutomation`。
- `AutomationDiagnostics`：URL、业务步骤、脱敏 DOM 摘要、截图、错误码和版本。

页面失败必须产生结构化诊断，禁止直接上传 Cookie、Authorization、完整 HTML 或敏感文档内容。

## 7. 失败处理原则

- 网络错误：指数退避，最多 3 次，区分可重试和不可重试错误。
- 页面超时：保存诊断后尝试一次安全刷新或新 Page 恢复。
- 浏览器崩溃：结束当前步骤，恢复 Browser Context，不重复已确认副作用。
- 文件占用：限定次数重试，并把文件名和用户可操作建议显示给用户。
- 磁盘不足：启动任务前检查预计空间，运行中再次检查。
- 取消：新步骤不再开始；当前 Playwright/文件操作在安全边界退出。
- 异常退出：SQLite 保留任务阶段和最近结果，下次启动提示恢复。

## 8. UI 原则

WPF 仅负责：

- 页面导航和输入校验。
- 绑定 ViewModel 状态。
- 展示当前步骤、进度、日志和可理解错误。
- 提供取消、重试、打开目录和诊断导出。

所有用户可见文本集中在资源字典，默认中文，预留英文资源。采用 DPI-independent WPF 布局，验收覆盖 100%、125%、150%、200%。

