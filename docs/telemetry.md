# TB-V3 客户端遥测

## 启用前提

遥测默认关闭。管理员必须先向软件使用者说明采集目的、字段、保存期限和退出方式并取得授权，然后在每台客户端的 `config/config.yaml` 中设置：

```yaml
telemetry:
  enabled: true
  consent_version: "2026-07"
  consent_recorded_at: "2026-07-20T00:00:00+08:00"
  token_env: TB_TELEMETRY_TOKEN
```

环境变量 `TB_TELEMETRY_TOKEN` 只保存 enrollment token，用于某个安装首次调用注册接口，不得写入 YAML、源码、日志或发布包。注册响应中的 `data.installation_token` 是该安装后续使用的唯一凭据；Windows 客户端使用当前用户 DPAPI 加密后原子保存到 `data/telemetry/installation_token.dpapi`，不会明文写入 YAML、SQLite 或日志。后续注册优先使用 installation token，其他会话、事件、错误和旧日志接口只使用 installation token，并始终发送 `X-Client-ID`。DPAPI 解密失败时客户端会清除旧安装身份和旧 outbox，再以新身份重新 enrollment，且不会影响主程序。服务器地址可通过 `server.url` 配置，也可由 `TB_TELEMETRY_URL` 环境变量覆盖。除回环地址开发环境外，遥测地址必须使用 HTTPS。`enabled: true` 只有在 `consent_version` 非空且 `consent_recorded_at` 是带时区的 ISO 8601 时间时才生效。用户拒绝或撤回授权时保持 `enabled: false` 并重启客户端；客户端不会创建新的状态目录或数据库，已有待发队列、安装凭据、安装身份和升级遥测标记会被清理，之后重新授权也不会补发旧数据。下载、上传和软件变更等核心功能不受影响。

## 协议

客户端注册时使用 enrollment token 或已存在的 installation token；服务端签发 installation token 后，队列才允许继续发送 session/event/error。所有请求均携带随机生成的 `X-Client-ID`。安装 ID 保存在 `data/telemetry/client_id`，不读取硬盘序列号、MAC 地址等硬件标识。时间统一使用 UTC RFC3339。

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/v1/client/register` | enrollment、注册随机安装 ID 与用户名，并签发/轮换 installation token |
| POST | `/api/v1/sessions/start` | 开始用户会话 |
| POST | `/api/v1/sessions/heartbeat` | 上报在线状态、当前功能和动作 |
| POST | `/api/v1/sessions/end` | 正常退出、注销或用户切换时结束会话 |
| POST | `/api/v1/events/batch` | 批量结构化行为事件 |
| POST | `/api/v1/errors/batch` | 批量脱敏错误事件 |
| GET | `/api/check_update` | 兼容既有升级检查 |
| POST | `/api/upload_log_batch` | 兼容旧日志；默认关闭 |

事件包含唯一 `event_id`，服务端应据此做幂等去重。客户端每 45 秒发送心跳；离线时 SQLite outbox 会持久保存，恢复后按指数退避重试。心跳按会话合并，队列达到上限时依次淘汰最旧心跳、旧日志、普通事件，避免无限占用磁盘。网络请求只在后台线程执行。

真实事件覆盖应用启动/退出、登录/注销、模块打开、下载、上传及数值进度、软件变更、升级检查/下载/安装和未处理异常。工作线程生成的状态文字只映射为固定的 `download_step`、`upload_step`、`software_change_step` 代码，不上传可能夹带姓名或路径的原文。用户名抓取失败时使用每个安装独立的 `unknown:<client_id>`，显示名为“待识别”，绝不把“已登录”当作真实姓名。

升级接口可以返回 64 位十六进制 `sha256`。客户端在安装前以流式方式计算下载文件的 SHA-256；不匹配或格式无效时立即删除临时包、记录失败事件并终止安装。为兼容旧版本记录，响应未提供 `sha256` 时仍可继续，但遥测明确记录 `verified=false`、`sha256_provided=false`。

## 隐私边界

客户端不上传密码、Token、Cookie、Authorization、`data/auth.json`、浏览器 storage state、页面正文、文档内容、截图、键盘鼠标输入或完整本地路径。路径型元数据只保存不可逆 SHA-256 短引用；路径中只有以至少三位数字开头、符合严格 ASCII 白名单的项目号/版本号段可以保留为可读标识。错误消息和堆栈统一去除带引号或普通形式的凭据、URL 查询参数、Windows/UNC/POSIX 本地路径，并丢弃 Playwright locator、DOM 摘要和 call log 细节。普通自然语言日志默认不上报；真实报表应使用结构化事件。

## 发布安全

发布脚本和 PyInstaller spec 只打包 `config/config.example.yaml`。首次运行时 `Settings` 在安装目录生成本地 `config/config.yaml`。真实配置、数据库、登录态和 `data/telemetry` 都被 `.gitignore` 排除，也不会进入升级 ZIP。

## 验证

```powershell
python -m unittest discover -s tests -v
python -m py_compile main.py utils\telemetry.py utils\backend_client.py
```
