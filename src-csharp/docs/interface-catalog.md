# TBTool 核心接口目录

## Domain

```csharp
public enum TaskExecutionState
{
    Pending, Running, WaitingForManualReview, Succeeded,
    Failed, Cancelling, Cancelled
}

public sealed record ProjectVersion(string Value);
public sealed record TaskId(string Value);
public sealed record TaskProgress(
    string TaskId, string Step, int Completed, int Total, string? Message);
```

领域接口只描述业务，不引用具体技术：

- `IProjectTask`：项目任务和版本信息。
- `ITaskExecutionRepository`：保存状态、步骤和恢复信息。
- `IFileNamingPolicy`：文件和目录命名规则。
- `ICustomerNameResolver`：客户名解析结果及来源。
- `ITaskStateMachine`：验证状态转换。

## Application

```csharp
public interface ILoginUseCase
{
    Task<LoginResult> ExecuteAsync(CancellationToken cancellationToken);
}

public interface IDownloadProjectsUseCase
{
    Task<DownloadSummary> ExecuteAsync(
        DownloadProjectsCommand command,
        IProgress<TaskProgress>? progress,
        CancellationToken cancellationToken);
}

public interface IUploadProjectsUseCase
{
    Task<UploadSummary> ExecuteAsync(
        UploadProjectsCommand command,
        IProgress<TaskProgress>? progress,
        CancellationToken cancellationToken);
}

public interface ISoftwareChangeUseCase
{
    Task<OperationResult> ExecuteAsync(
        SoftwareChangeCommand command,
        IProgress<TaskProgress>? progress,
        CancellationToken cancellationToken);
}
```

端口接口：

- `IBrowserSession`
- `ITeambitionAutomation`
- `IProjectFileService`
- `IPdfTextExtractor`
- `IOcrService`
- `IExcelReader`
- `IDocumentTemplateService`
- `IBackendClient`
- `IUpdateCoordinator`
- `ISecureCredentialStore`
- `IDiagnosticArtifactStore`
- `IConnectivityChecker`

## Infrastructure

实现类建议：

- `SqliteTaskExecutionRepository`
- `DpapiCredentialStore`
- `LocalFileService`
- `HttpBackendClient`
- `BoundedLogQueue`
- `OpenXmlOverviewDesignService`
- `ExcelDataReaderAdapter` 或 `NpoiExcelAdapter`
- `PdfExtractorAdapter`
- `OnnxOcrAdapter`

## Shared 更新协议

```csharp
public sealed record UpdateManifest(
    string Version,
    string MinimumSupportedVersion,
    string Channel,
    bool Mandatory,
    string ReleaseNotes,
    Uri PackageUri,
    long PackageSize,
    string Sha256,
    string Signature,
    DateTimeOffset PublishedAt);
```

服务端必须返回白名单字段，客户端校验：语义化版本、渠道、HTTPS、包大小、SHA-256、签名、最低版本和发布日期。

## Server API 初步契约

- `POST /api/v1/clients/register`
- `POST /api/v1/clients/heartbeat`
- `GET /api/v1/updates/check`
- `POST /api/v1/logs/batch`
- `POST /api/v1/crashes`
- `POST /api/v1/tasks/metrics`
- `POST /api/v1/diagnostics`

后台管理端另行实现，不复用桌面端 ViewModel 或业务服务。

