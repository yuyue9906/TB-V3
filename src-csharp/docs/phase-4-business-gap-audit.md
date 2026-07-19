# 阶段 4 最终业务迁移差异审计

审计日期：2026-07-14

审计范围：`gui/worker.py`、`gui/upload_worker.py`、`gui/software_change_worker.py`、`pages/base_page.py`、`pages/task_page.py`、`utils/file_handler.py`、`utils/customer_name_cache.py`、`utils/doc_overview_design.py`，以及 C# Desktop/Application/Automation/Infrastructure 和测试项目。

## 当前结论

下载、上传和软件变更三个 WPF 入口均已接入 Application 用例，不再是禁用占位。纯业务规则、文件系统、Excel/DOCX 后处理、浏览器下载和软件变更受控 DOM 流程已自动验证。真实 Teambition DOM、账号权限和线上文件库写操作尚未执行，因此整体状态是“代码闭环完成，待现场业务验收”，不能标记为生产验收通过。

PDF 首页渲染/OCR、钉钉在线项目汇总表回退、需求表截图嵌入和异常退出恢复提示仍未迁移完成。这四项依赖可再分发 OCR/PDF 方案、脱敏样本或产品交互确认，不得伪装为已完成。

## Python 到 C# 对照状态

| 业务 | Python 原行为 | C# 实现 | 验证状态 | 剩余风险 |
|---|---|---|---|---|
| 下载任务筛选 | “低压户储”且排除激活、变更、软件需求分析、概要设计；标题和时间双重匹配 | `TeambitionBusinessRules`、`TeambitionTaskPage` | 单元测试 + 本地 DOM 通过 | 线上 class 名变化 |
| 日期文本 | 绝对日期、今天/昨天/前天/明天/后天、周标签 | `BuildDateLabels` | 单元测试通过 | 无 |
| 两级查重 | 本地目录名子串 + 本轮版本集合 | `DownloadProjectsUseCase`、`FileSystemProjectWorkspaceService` | 单元/集成测试通过 | 真实历史目录命名样本待补充 |
| 任务状态 | 待启动切换进行中；失败时降级继续 | `EnsureInProgressBestEffortAsync` | 代码审查通过 | 线上状态菜单待现场验证 |
| 项目文件区 | 前往项目、文件页、精确版本目录、需求资料 | 集中页面对象与选择器 | 精确目录本地 DOM 通过 | 导航及权限待现场验证 |
| 客户英文缩写 | 按项目号从规格/确认书文件名向前提取 | 纯规则实现 | 单元/DOM 测试通过 | 特殊命名样本待补充 |
| 下载附件 | 逐文件下载、120 秒超时、保存到输入文件 | `DownloadAllAsync` | Chromium 下载落盘测试通过 | 线上权限/大文件/弱网待验证 |
| 本地项目结构 | 项目序号、四类子目录、模板复制与占位符重命名 | `FileSystemProjectWorkspaceService` | 临时目录集成测试通过 | 真实模板内容待对比 |
| 客户中文名 Excel | 本地汇总表按项目版本查中文名并重命名 | `ProjectPostProcessingService` + ExcelDataReader | 合成 `.xlsx` 集成测试通过 | `.xls` 由库支持但无脱敏 BIFF 样本验证 |
| PDF/OCR 客户名 | PDF 首页 2x 渲染、中文 OCR、拼音首字母匹配 | 尚未实现 | 未验证 | 缺模型、PDF 样本和许可证确认 |
| 钉钉在线回退 | 本地未命中时下载/采集在线项目汇总表 | 尚未实现 | 未验证 | 登录、DOM、隐私和在线表格权限 |
| 概要设计文本 | 提取 PCB、原程序版本、项目号并写入 DOCX | ExcelDataReader + Open XML SDK | 合成 Excel/DOCX 集成测试通过 | 真实模板样式兼容待验证 |
| 需求表截图 | Office COM 截图，失败时 PIL 渲染，嵌入 DOCX | 尚未实现 | 未验证 | Office 占用、缩放、图片渲染一致性 |
| 关联任务/结果 | 回主页处理同版本待启动任务；成功/跳过/失败 | 下载用例 + WPF 统计 | 编排代码和规则测试通过 | 线上关联任务待现场验证 |
| 任务状态持久化 | 原版无完整恢复；新要求需恢复提示 | SQLite 保存 Running/Success/Failure/Cancel/Review | SQLite 写入通过 | 尚无启动时未完成任务查询与恢复提示 |
| 上传输入扫描 | 只接受“输出文件”；递归分类；必需/可选文件规则 | `UploadInputScanner` | 集成测试通过 | 中文长路径和 Office 占用待现场验证 |
| 上传版本/MD5 | 路径提取版本；MD5 大写、字节、创建时间 | 业务规则 + `FileMetadataService` | 单元/集成测试通过 | 大文件性能待验证 |
| 概要设计上传 | 匹配概要设计任务，上传到指定目录，工时 0.2 | `TeambitionUploadPage` | 任务分支 DOM 测试通过 | 文件选择、上传完成和在线文件库待现场验证 |
| 编码调试上传 | 排除概要设计任务，上传必需文件和可选审查报告，填写用户工时 | 上传用例与页面对象 | 分类/任务分支测试通过 | 完整线上写流程待现场验证 |
| 上传输入错误 | 单项失败、提示原因、截图并停止本批 | 结构化失败结果 + 脱敏诊断 | 编译和扫描异常测试通过 | 线上截图故障注入待验证 |
| 人工校验 | 保留全部页面；UI 立即可开始下一批；关闭全部页面后释放 | `ManualReviewSessionRegistry` | 生命周期代码复核通过 | 需要人工关闭页面验收 |
| 软件变更 | 标题、当前用户、截止日、项目/无项目、类型、迭代、位置确认 | `TeambitionSoftwareChangePage` | 12 步本地 DOM 测试通过 | 线上弹层/隐藏元素待现场验证 |
| 最终创建边界 | Python 不点击最终创建 | 保留人工确认，不提交最终创建 | 自动测试确认未点击 | 无 |
| 自动化诊断 | Python 主要截图 | 截图 + 脱敏 URL/页面摘要/错误/选择器/重试/任务 ID/版本 | 代码审查通过 | 真实错误页故障注入待验证 |

## 已发现的 Python 缺陷与兼容决策

- Python 的 `get_existing_project_versions` 返回保存目录下全部名称。C# 保持“目录名包含版本号即跳过”的业务结果，但只扫描目录，避免普通文件误判。
- Python 使用固定等待和 `time.sleep`。C# 保持步骤顺序，改为 Playwright 条件等待或可取消延迟，不阻塞 UI 线程。
- Python 多处捕获所有异常后继续。C# 只在任务状态切换、工时已填写等明确降级点继续；关键失败返回错误码并生成诊断。
- Python 软件变更不点击最终创建，C# 同样只填表并等待人工确认。
- Python 上传释放 UI 后轮询浏览器。C# 用托管人工校验会话，不占用上传命令；只有所有页面关闭或浏览器断开才释放上下文。
- NPOI 2.8.0 构建要求显式接受附加 OSMF EULA，因此未自动接受，也未纳入商业发布依赖；Excel 读取改用 MIT 许可的 ExcelDataReader。

## 本轮自动验证证据

- `dotnet build TBTool.sln -c Release --no-restore`：0 警告，0 错误。
- 单元测试：27/27 通过。
- 集成测试：24/24 通过。
- 覆盖：规则、VM 输入、DPAPI、SQLite、共享浏览器、登录失效、工作区、上传分类与 MD5、客户 Excel、需求 Excel、DOCX、浏览器下载、软件变更 12 步和不自动提交。

## 现场验收门槛

1. 使用测试账号和测试项目执行一次下载，核对任务筛选、权限、大文件、目录和关联任务状态。
2. 使用测试文件执行概要设计及编码上传，核对文件库目录、上传结果、MD5 文本、0.2/用户工时及人工校验并发行为。
3. 用测试项目走软件变更流程，核对负责人、无项目分支、项目、类型、迭代，并确认必须人工最终提交。
4. 提供至少一组脱敏规格确认书 PDF、`.xls` 需求表、客户汇总表和概要设计模板后，完成 PDF/OCR、BIFF `.xls`、截图与模板样式对比。
5. 选择 OCR/PDF 模型及许可证后，才能把文档后处理标记为完整迁移。
