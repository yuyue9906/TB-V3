# 第三方库评估清单

评估日期：2026-07-14

| 能力 | 当前选择 | 用途与维护状态 | 替代方案 | 许可证/商业发布结论 |
|---|---|---|---|---|
| WPF/MVVM | 纯 WPF + 项目内轻量 MVVM | 避免额外 UI 框架，现有规模可控 | CommunityToolkit.Mvvm | 无新增第三方许可证；后续样板代码明显增长时再评估 MIT 的 Toolkit |
| 浏览器自动化 | Microsoft.Playwright 1.61.0 | 登录、下载、上传、软件变更；微软维护 | Selenium | Apache-2.0；浏览器二进制需单独记录版本、来源、体积和安全更新 |
| SQLite | Microsoft.Data.Sqlite 10.0.9 | 任务状态与后续本地队列；微软维护 | EF Core SQLite、原生 SQLite | MIT；同时记录 SQLite 原生二进制声明 |
| Excel `.xls/.xlsx` | ExcelDataReader 3.9.0 | 只读客户汇总表和需求表；项目活跃维护，支持 BIFF `.xls` 与 Open XML `.xlsx` | ClosedXML、Office Interop、NPOI | MIT，适合商业发布；当前只用合成 `.xlsx` 验证，`.xls` 仍需脱敏样本 |
| Excel 候选（未采用） | NPOI 2.8.0 | 可读写 `.xls/.xlsx` | ExcelDataReader + Open XML SDK | Apache-2.0 之外，当前构建要求显式接受 OSMF EULA；未获得产品/法务确认，不自动接受、不纳入发布 |
| DOCX | DocumentFormat.OpenXml 3.5.1 | 无 Office 环境读写 DOCX；微软维护 | Office Interop、商业文档 SDK | MIT，适合商业发布；复杂样式、图片关系仍需模板回归 |
| PDF 文本/渲染 | 尚未选定 | Python 使用 PyMuPDF 首页渲染供 OCR | PdfPig + PDFium、Windows.Data.Pdf、商业 PDF SDK | MuPDF 路线可能涉及 AGPL/商业授权；未完成许可证和样本评估前不引入 |
| OCR | 尚未选定 | 目标为中文 OCR 和客户拼音首字母匹配 | ONNX Runtime + 已授权模型、Windows OCR、商业 OCR | ONNX Runtime 本身 MIT，但模型、字典、字体和 CPU 性能必须单独验收；当前没有可再分发模型 |
| 日志 | Microsoft.Extensions.Logging | 本地日志和结构化诊断 | Serilog | Microsoft 扩展包 MIT；上传前仍需统一脱敏与有界队列 |
| 安装 | 尚未实施 | MSI/EXE、升级、回滚、签名 | WiX Toolset、Advanced Installer | 进入发布阶段再根据许可证和 CI 签名能力决策 |

## 已执行的依赖决策

1. 不接受或绕过 NPOI 的附加构建许可开关；改用 ExcelDataReader 只读 Excel，并用 Open XML SDK 写 DOCX。
2. 不为“功能看似完成”而临时引入来源或模型许可证不清晰的 OCR 包。
3. 不以 Office Interop 作为核心路径；需求表截图若最终使用 COM，只能作为检测到 Office 后的兼容适配器，并必须处理进程释放和文件占用。
4. PDF/OCR 采用可替换端口，最终选型不得侵入 WPF 或业务编排层。

## 发布前必做

1. 导出直接和传递依赖，运行 NuGet 漏洞扫描并生成 SBOM。
2. 记录 NuGet、Chromium、OCR 模型、字体和原生二进制的版本、哈希、来源与许可证。
3. 验证 self-contained 发布物没有携带不允许再分发的文件。
4. 对 OCR 模型和浏览器二进制做签名/哈希管理，并建立安全更新流程。
5. 使用真实但脱敏的 `.xls/.xlsx/.docx/.pdf` 回归样本验证格式和中文内容。

## 参考来源

- ExcelDataReader: https://www.nuget.org/packages/ExcelDataReader/ ，https://github.com/ExcelDataReader/ExcelDataReader
- Open XML SDK: https://www.nuget.org/packages/DocumentFormat.OpenXml ，https://github.com/dotnet/Open-XML-SDK
- NPOI: https://www.nuget.org/packages/NPOI ，https://github.com/nissl-lab/npoi
- ONNX Runtime: https://www.nuget.org/packages/Microsoft.ML.OnnxRuntime/ ，https://github.com/microsoft/onnxruntime
