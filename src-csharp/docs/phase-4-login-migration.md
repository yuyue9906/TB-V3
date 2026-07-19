# 阶段 4：登录与 Playwright 基础迁移记录

## 当前状态

状态：阶段 A 的共享已登录会话基础在本地模拟环境已完成；真实 Teambition 扫码登录和真实账号 storage state 仍需人工验收，因此整个登录模块不得标记为完全完成。

## Python 行为对照

| Python 行为 | C# 实现 | 验证 |
|---|---|---|
| 启动有头 Chromium | `PlaywrightLoginAutomation` | 编译通过，真实站点待人工验收 |
| 打开 Teambition 登录页 | `TeambitionLoginOptions.LoginUri` | 本地伪站点通过 |
| DOM 提取用户名 | 集中用户名选择器 | 本地伪站点通过 |
| `/api/users/me` 提取用户名 | BrowserContext 共享 Cookie 的 APIRequest | 本地伪站点通过 |
| URL 离开 login 判断成功 | 登录轮询状态机 | 本地伪站点通过 |
| “我的任务”可见判断成功 | `GetByText("我的任务")` | 本地伪站点通过 |
| 登录 UI 消失判断成功 | 集中登录 UI 选择器 | 代码覆盖，真实 DOM 待验收 |
| 无法取用户名时保留已登录状态 | 用户名回退为“已登录” | LoginUseCase 测试通过 |
| 保存明文 `auth.json` | DPAPI CurrentUser 加密文件 | 集成测试通过，文件不含明文 Cookie |
| 关闭浏览器 | `finally` 关闭 Browser | Chromium 冒烟测试通过 |
| 用户取消 | CancellationToken + UI 取消按钮 | 代码路径已实现，真实窗口待人工验收 |

## 验证结果

- `.NET SDK 10.0.100` 安装成功。
- Release build：0 警告，0 错误。
- UnitTests：4/4 通过。
- IntegrationTests：5/5 通过。
- Chromium revision 1228 启动、渲染、关闭通过。
- WPF 使用项目内 .NET 10 Runtime 启动成功，SQLite 在启动后创建成功。
- NuGet 全部直接/传递依赖：未发现已知漏洞。

## 已修正问题

1. `Microsoft.Data.Sqlite 10.0.0` 的传递依赖包含高危漏洞，升级到 10.0.9，并显式使用 `SQLitePCLRaw.bundle_e_sqlite3 3.0.3`。
2. SQLite 默认连接池导致数据库文件句柄残留，当前短连接仓储关闭连接池。
3. SQLite 初始化从 `MainWindow.Loaded` 移到窗口显示前，确保 Shell 出现时基础设施已就绪。
4. 开发机系统只有 .NET 6 Runtime，开发启动需使用项目 `.dotnet\dotnet.exe`；正式发布采用 self-contained。

## 下一验收点

1. 用户在真实 Teambition 登录页扫码。
2. 验证真实 DOM/API 是否能取得用户名。
3. 验证 DPAPI 状态可被新 BrowserContext 加载并访问“我的任务”。
4. 验证关闭浏览器与点击取消均不残留 Chromium 进程。

## 阶段 A：登录态加载与共享浏览器会话

新增 `ITeambitionBrowserSessionManager`，后续下载、上传和软件变更自动化统一通过该接口获取受管理的 `Browser`、`BrowserContext` 和首个 `Page`。调用方必须释放会话租约；Generic Host 停止时，管理器会取消创建过程并关闭所有仍活动的 Context 和 Browser。

### Python 行为对照

| Python 行为 | C# 阶段 A 实现 | 结果 |
|---|---|---|
| 检查 `auth.json` 是否存在 | 从 `ISecureLoginStateStore` 加载 DPAPI CurrentUser 加密文件 | DPAPI 端到端测试通过 |
| 检查 `cookies/origins` 非空 | 解密后解析 Playwright storage state JSON，并验证结构 | 缺失、空状态和损坏 JSON 测试通过 |
| 每个 Worker 自行创建 Browser/Context/Page | `BrowserSessionManager` 统一创建和跟踪会话租约 | 本地 Playwright 测试通过 |
| `storage_state=auth_path` | `BrowserNewContextOptions.StorageState` 直接加载解密后的内存 JSON | 本地模拟登录态测试通过 |
| 打开“我的任务”后等待 2 秒 | 可配置 `SessionValidationDelay`，默认保持 2 秒 | 行为兼容 |
| URL 跳转到 login 判定 Cookie 失效 | login URL、HTTP 401/403 均返回 `LOGIN_STATE_EXPIRED` | 重定向和 401 测试通过 |
| 上传/变更后覆盖保存 `auth.json` | `PersistLoginStateAsync` 经安全存储端口重新 DPAPI 加密 | 状态刷新测试通过 |
| Worker `finally` 关闭 Context/Playwright | 会话幂等释放；管理器退出时兜底关闭全部 Browser | 释放测试及进程检查通过 |

### 错误码

- `LOGIN_STATE_MISSING`：没有本地登录凭证。
- `LOGIN_STATE_INVALID`：DPAPI 文件、序列化数据或 storage state 结构无效。
- `LOGIN_STATE_EXPIRED`：任务页重定向登录页，或服务端返回 401/403。
- `SESSION_BROWSER_CLOSED`：验证期间浏览器异常退出。
- `SESSION_NAVIGATION_FAILED`：Playwright 页面导航失败。
- `SESSION_UNEXPECTED_FAILURE`：未分类的会话初始化错误。

### 自动化验证

- 有效登录态创建已认证 Context。
- 真实 DPAPI 临时加密文件到 Context 的端到端加载。
- 登录态缺失、JSON 损坏、重定向登录页和 401。
- CancellationToken 传播。
- Context storage state 安全刷新。
- 单会话释放及 Host 级管理器释放。
- 测试完成后 Playwright 浏览器进程检查为 0。

### 尚未验证

- 真实 Teambition 当前页面是否仍采用相同登录重定向行为。
- 用户现有 DPAPI storage state 在真实“我的任务”页面的有效性。
- 用户手动关闭有头浏览器、网络中断和 Chromium 崩溃的真实交互场景。
