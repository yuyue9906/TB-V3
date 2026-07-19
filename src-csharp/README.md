# TBTool C# 基础框架

本目录是 Python 版本的并行重构工程。当前阶段只完成基础框架，不包含下载、上传和软件变更业务迁移。

## 环境

- 项目根目录 `.dotnet` 中的 .NET SDK 10.0.100，或兼容的 .NET 10 SDK
- Windows 10/11
- WPF Desktop Runtime（self-contained 发布时无需单独安装）

## 构建和测试

在 `src-csharp` 目录执行：

```powershell
..\.dotnet\dotnet.exe restore TBTool.sln
..\.dotnet\dotnet.exe build TBTool.sln --configuration Release --no-restore
..\.dotnet\dotnet.exe test TBTool.sln --configuration Release --no-build -m:1
```

已在项目根目录 `.dotnet` 安装 SDK 10.0.100。集成测试包含真实 Chromium 进程，使用 `-m:1` 串行运行，避免多个测试宿主同时争用内存。

## 当前已实现

- 分层解决方案和项目引用
- WPF Shell 和三个业务模式占位页
- Generic Host、依赖注入和全局异常入口
- AppData 路径规则
- SQLite 任务状态表初始化
- 基础任务状态机
- 基础单元测试和集成测试
- 独立 Updater 占位进程
- Playwright 1.61.0 Runtime 和 Chromium 1228
- 登录多条件判定、取消和诊断截图
- DPAPI CurrentUser 加密登录态
- 登录/注销 WPF 状态绑定

## 尚未实现

- 真实 Teambition 扫码登录人工验收
- 已保存登录态加载到后续自动化 BrowserContext
- 下载、上传、软件变更用例
- OCR、PDF、Excel、DOCX 处理
- 正式日志脱敏和后台队列
- 签名校验、更新替换、健康检查和回滚
