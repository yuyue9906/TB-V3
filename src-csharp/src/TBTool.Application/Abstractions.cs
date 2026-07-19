using TBTool.Domain;

namespace TBTool.Application;

public sealed record TaskProgress(string TaskId, string Step, int Completed, int Total, string? Message);
public sealed record ProjectOperationItem(string Version, string DisplayName, string Status, string? Error = null);
public sealed record OperationResult(
    bool Succeeded,
    string? ErrorCode = null,
    string? UserMessage = null,
    IReadOnlyList<ProjectOperationItem>? Items = null,
    bool WaitingForManualReview = false);
public sealed record LoginProgress(string Step, string Message);
public sealed record LoginResult(bool Succeeded, string? UserName, string? ErrorCode = null, string? UserMessage = null);
public sealed record LoginAutomationResult(bool Succeeded, string? UserName, string? StorageStateJson, string? ErrorCode = null, string? UserMessage = null);
public sealed record StoredLoginState(string UserName, string StorageStateJson, DateTimeOffset SavedAt);
public sealed record DownloadProjectsCommand(DateOnly TargetDate, string SavePath);
public sealed record UploadProjectsCommand(IReadOnlyList<string> Items, decimal ActualHours);
public sealed record SoftwareChangeCommand(string Title, string ProjectNumber, string Iteration);
public sealed record ProjectWorkspace(
    string ProjectDirectory,
    string InputDirectory,
    string OutputDirectory,
    IReadOnlyList<string> Warnings);
public sealed record ProjectPostProcessRequest(ProjectWorkspace Workspace, string CustomerAbbreviation, string ProjectVersion, string VersionFolderText);
public sealed record ProjectPostProcessResult(string ProjectDirectory, string? CustomerChineseName, IReadOnlyList<string> Warnings);

public interface ILoginUseCase
{
    Task<LoginResult> ExecuteAsync(IProgress<LoginProgress>? progress, CancellationToken cancellationToken);
    Task<StoredLoginState?> GetCurrentAsync(CancellationToken cancellationToken);
    Task LogoutAsync(CancellationToken cancellationToken);
}

public interface ILoginAutomation
{
    Task<LoginAutomationResult> LoginAsync(IProgress<LoginProgress>? progress, CancellationToken cancellationToken);
}

public interface ISecureLoginStateStore
{
    Task SaveAsync(StoredLoginState state, CancellationToken cancellationToken);
    Task<StoredLoginState?> LoadAsync(CancellationToken cancellationToken);
    Task ClearAsync(CancellationToken cancellationToken);
}

public interface IDownloadProjectsUseCase
{
    Task<OperationResult> ExecuteAsync(DownloadProjectsCommand command, IProgress<TaskProgress>? progress, CancellationToken cancellationToken);
}

public interface IUploadProjectsUseCase
{
    Task<OperationResult> ExecuteAsync(UploadProjectsCommand command, IProgress<TaskProgress>? progress, CancellationToken cancellationToken);
}

public interface ISoftwareChangeUseCase
{
    Task<OperationResult> ExecuteAsync(SoftwareChangeCommand command, IProgress<TaskProgress>? progress, CancellationToken cancellationToken);
}

public interface ITaskExecutionRepository
{
    Task InitializeAsync(CancellationToken cancellationToken);
    Task SaveStateAsync(TaskId taskId, TaskExecutionState state, string? message, CancellationToken cancellationToken);
}

public interface IProjectWorkspaceService
{
    IReadOnlySet<string> GetExistingDirectoryNames(string basePath);
    Task<ProjectWorkspace> PrepareAsync(string basePath, string customerName, string projectVersion, CancellationToken cancellationToken);
}

public interface IUploadInputScanner
{
    Task<UploadFileSet> ScanAsync(string outputDirectory, CancellationToken cancellationToken);
}

public interface IFileMetadataService
{
    Task<string> BuildUploadDescriptionAsync(IReadOnlyList<string> filePaths, CancellationToken cancellationToken);
}

public interface IProjectPostProcessingService
{
    Task<ProjectPostProcessResult> ProcessAsync(ProjectPostProcessRequest request, CancellationToken cancellationToken);
}
