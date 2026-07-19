using Microsoft.Extensions.Logging;
using Microsoft.Playwright;
using System.Security.Cryptography;
using TBTool.Application;
using TBTool.Domain;

namespace TBTool.Automation;

internal sealed class DownloadProjectsUseCase(
    ITeambitionBrowserSessionManager sessionManager,
    IProjectWorkspaceService workspaceService,
    IProjectPostProcessingService postProcessingService,
    ITaskExecutionRepository executionRepository,
    TeambitionLoginOptions options,
    AutomationDiagnosticCollector diagnostics,
    ILogger<TeambitionTaskPage> pageLogger,
    ILogger<DownloadProjectsUseCase> logger) : IDownloadProjectsUseCase
{
    public async Task<OperationResult> ExecuteAsync(DownloadProjectsCommand command, IProgress<TaskProgress>? progress, CancellationToken cancellationToken)
    {
        if (command.TargetDate.Year != DateTime.Today.Year)
            return new(false, "DOWNLOAD_DATE_OUT_OF_RANGE", "任务日期必须在当前年份内。");
        if (string.IsNullOrWhiteSpace(command.SavePath))
            return new(false, "DOWNLOAD_PATH_REQUIRED", "请选择下载保存路径。");

        var openResult = await sessionManager.OpenAsync(new BrowserSessionRequest(AcceptDownloads: true), cancellationToken);
        if (!openResult.Succeeded || openResult.Session is null)
            return new(false, openResult.ErrorCode, openResult.UserMessage);

        await using var session = openResult.Session;
        var taskPage = new TeambitionTaskPage(session.Page, pageLogger);
        var results = new List<ProjectOperationItem>();
        var processed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var allMatched = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        string? currentVersion = null;

        try
        {
            Directory.CreateDirectory(command.SavePath);
            var existing = workspaceService.GetExistingDirectoryNames(command.SavePath);
            while (true)
            {
                cancellationToken.ThrowIfCancellationRequested();
                progress?.Report(new("download", "正在打开我的任务页面", 0, 10, null));
                await taskPage.NavigateAsync(options.TaskUri, cancellationToken);

                var processedNames = existing.Concat(processed).ToHashSet(StringComparer.OrdinalIgnoreCase);
                var scan = await taskPage.FindAndOpenNextDownloadTaskAsync(command.TargetDate, processedNames, cancellationToken);
                foreach (var pair in scan.AllMatchedVersions)
                    allMatched[pair.Key] = pair.Value;
                if (!scan.HasNewTask || string.IsNullOrWhiteSpace(scan.SelectedVersion))
                    break;

                currentVersion = scan.SelectedVersion;
                processed.Add(currentVersion);
                var taskId = new TaskId($"download:{command.TargetDate:yyyyMMdd}:{currentVersion}");
                await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Running, "正在执行下载", cancellationToken);

                try
                {
                    progress?.Report(new(taskId.Value, "检查并切换任务状态", 1, 10, currentVersion));
                    await taskPage.EnsureInProgressBestEffortAsync(cancellationToken);
                    progress?.Report(new(taskId.Value, "进入项目文件区", 2, 10, currentVersion));
                    await taskPage.NavigateToProjectFilesAsync(cancellationToken);
                    progress?.Report(new(taskId.Value, "查找项目版本目录", 3, 10, currentVersion));
                    var folderText = await taskPage.OpenVersionFolderAsync(currentVersion, cancellationToken);
                    progress?.Report(new(taskId.Value, "进入需求资料目录", 4, 10, currentVersion));
                    await taskPage.OpenDemandMaterialsAsync(cancellationToken);
                    progress?.Report(new(taskId.Value, "从规格文件名提取客户缩写", 5, 10, currentVersion));
                    var customer = await taskPage.ExtractCustomerAbbreviationAsync(currentVersion, cancellationToken);
                    if (string.IsNullOrWhiteSpace(customer))
                        throw new InvalidOperationException("未能从规格/确认书文件名提取客户英文缩写。");

                    progress?.Report(new(taskId.Value, "创建本地项目目录并复制模板", 6, 10, currentVersion));
                    var workspace = await workspaceService.PrepareAsync(command.SavePath, customer, currentVersion, cancellationToken);
                    progress?.Report(new(taskId.Value, "下载需求资料", 7, 10, currentVersion));
                    var downloadedCount = await taskPage.DownloadAllAsync(workspace.InputDirectory, cancellationToken);
                    if (downloadedCount == 0)
                        throw new InvalidOperationException("没有检测到可下载文件，可能没有文件权限。");

                    progress?.Report(new(taskId.Value, "处理客户名称、Excel 和概要设计文档", 8, 10, currentVersion));
                    var postProcess = await postProcessingService.ProcessAsync(
                        new(workspace, customer, currentVersion, folderText), cancellationToken);

                    progress?.Report(new(taskId.Value, "返回主页处理关联任务", 9, 10, $"已下载 {downloadedCount} 个文件"));
                    await taskPage.NavigateAsync(options.TaskUri, cancellationToken);
                    await taskPage.SwitchSiblingStatusBestEffortAsync(currentVersion, cancellationToken);
                    var loginStateWarning = await PersistLoginStateBestEffortAsync(session, currentVersion, cancellationToken);

                    var warnings = workspace.Warnings.Concat(postProcess.Warnings)
                        .Concat(loginStateWarning is null ? [] : [loginStateWarning])
                        .ToArray();
                    var warning = warnings.Length == 0 ? null : string.Join("；", warnings);
                    results.Add(new(currentVersion, Path.GetFileName(postProcess.ProjectDirectory), "成功", warning));
                    await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Succeeded, $"下载完成；文件库目录：{folderText}", cancellationToken);
                    progress?.Report(new(taskId.Value, "下载完成", 10, 10, currentVersion));
                }
                catch (OperationCanceledException)
                {
                    await SaveCancelledBestEffortAsync(taskId);
                    throw;
                }
                catch (Exception ex) when (ex is PlaywrightException or IOException or UnauthorizedAccessException or InvalidOperationException)
                {
                    var diagnostic = await diagnostics.CaptureAsync(session.Page, "下载任务", taskId.Value, ex, DownloadSelectors, 0, cancellationToken);
                    logger.LogError(ex, "Download failed for {ProjectVersion}; diagnostic={Diagnostic}.", currentVersion, diagnostic);
                    results.Add(new(currentVersion, currentVersion, "失败", ex.Message));
                    await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Failed, ex.Message, cancellationToken);
                }
            }

            foreach (var pair in allMatched.Where(pair => !processed.Contains(pair.Key)))
                results.Add(new(pair.Key, pair.Key, "跳过", $"本地已存在或无需处理；任务时间：{pair.Value}"));

            var failed = results.Count(item => item.Status == "失败");
            var message = $"下载任务完成：成功 {results.Count(item => item.Status == "成功")}，跳过 {results.Count(item => item.Status == "跳过")}，失败 {failed}。";
            return new(failed == 0, failed == 0 ? null : "DOWNLOAD_PARTIAL_FAILURE", message, results);
        }
        catch (OperationCanceledException)
        {
            throw;
        }
        catch (Exception ex) when (ex is PlaywrightException or IOException or UnauthorizedAccessException)
        {
            var taskId = currentVersion is null ? "download" : $"download:{currentVersion}";
            var diagnostic = await diagnostics.CaptureAsync(session.Page, "下载流程初始化", taskId, ex, DownloadSelectors, 0, cancellationToken);
            logger.LogError(ex, "Download workflow failed; diagnostic={Diagnostic}.", diagnostic);
            return new(false, "DOWNLOAD_AUTOMATION_FAILED", "下载自动化失败，请查看诊断信息后重试。", results);
        }
    }

    private async Task SaveCancelledBestEffortAsync(TaskId taskId)
    {
        try { await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Cancelled, "用户取消", CancellationToken.None); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { logger.LogWarning(ex, "Could not persist cancellation for {TaskId}.", taskId.Value); }
    }

    private async Task<string?> PersistLoginStateBestEffortAsync(
        ITeambitionBrowserSession session,
        string projectVersion,
        CancellationToken cancellationToken)
    {
        try
        {
            await session.PersistLoginStateAsync(cancellationToken);
            return null;
        }
        catch (Exception ex) when (ex is PlaywrightException or IOException or UnauthorizedAccessException or CryptographicException)
        {
            logger.LogWarning(ex, "Could not refresh login state after downloading {ProjectVersion}.", projectVersion);
            return "下载已完成，但登录态刷新失败；下次启动时可能需要重新登录。";
        }
    }

    private static readonly string[] DownloadSelectors =
    [
        TeambitionSelectors.TaskItem, TeambitionSelectors.TaskStatus, TeambitionSelectors.ProjectLink,
        TeambitionSelectors.ProjectFileTab, TeambitionSelectors.ElasticTitle,
        TeambitionSelectors.DemandMaterials, TeambitionSelectors.DownloadButton
    ];
}
