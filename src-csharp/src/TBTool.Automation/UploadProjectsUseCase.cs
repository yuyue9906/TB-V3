using Microsoft.Extensions.Logging;
using Microsoft.Playwright;
using TBTool.Application;
using TBTool.Domain;

namespace TBTool.Automation;

internal sealed class UploadProjectsUseCase(
    ITeambitionBrowserSessionManager sessionManager,
    IUploadInputScanner scanner,
    IFileMetadataService metadataService,
    ITaskExecutionRepository executionRepository,
    TeambitionLoginOptions options,
    AutomationDiagnosticCollector diagnostics,
    ManualReviewSessionRegistry manualReviewSessions,
    ILogger<TeambitionUploadPage> pageLogger,
    ILogger<UploadProjectsUseCase> logger) : IUploadProjectsUseCase
{
    public async Task<OperationResult> ExecuteAsync(UploadProjectsCommand command, IProgress<TaskProgress>? progress, CancellationToken cancellationToken)
    {
        if (command.Items.Count == 0)
            return new(false, "UPLOAD_ITEMS_REQUIRED", "请添加名为“输出文件”的待上传文件夹。");
        if (command.ActualHours is < 0 or > 999.9m || decimal.Round(command.ActualHours, 1) != command.ActualHours)
            return new(false, "UPLOAD_HOURS_INVALID", "实际工时必须是 0 到 999.9 之间且最多一位小数。");

        var openResult = await sessionManager.OpenAsync(new BrowserSessionRequest(), cancellationToken);
        if (!openResult.Succeeded || openResult.Session is null)
            return new(false, openResult.ErrorCode, openResult.UserMessage);

        var session = openResult.Session;
        var keepForManualReview = false;
        var results = new List<ProjectOperationItem>();
        var currentPage = session.Page;
        try
        {
            for (var itemIndex = 0; itemIndex < command.Items.Count; itemIndex++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                UploadFileSet? input = null;
                TaskId? taskId = null;
                try
                {
                    input = await scanner.ScanAsync(command.Items[itemIndex], cancellationToken);
                    taskId = new TaskId($"upload:{input.ProjectVersion}:{Guid.NewGuid():N}");
                    await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Running, "正在上传", cancellationToken);
                    if (input.OverviewDesignFile is not null)
                    {
                        var overviewPage = new TeambitionUploadPage(session.Page, metadataService, pageLogger);
                        currentPage = session.Page;
                        progress?.Report(new(taskId.Value, "定位概要设计任务", itemIndex * 24, command.Items.Count * 24, input.ProjectVersion));
                        await overviewPage.NavigateAsync(options.TaskUri, cancellationToken);
                        if (!await overviewPage.FindAndOpenTaskAsync(input.ProjectVersion, overviewDesign: true, cancellationToken))
                            throw new InvalidOperationException($"未找到版本号“{input.ProjectVersion}”的概要设计任务。");
                        await overviewPage.UploadAndFillAsync(
                            [input.OverviewDesignFile], input.ProjectVersion, "软件需求分析（概要设计）", command.ActualHours,
                            (step, message) => progress?.Report(new(taskId.Value, message, itemIndex * 24 + step, command.Items.Count * 24, input.ProjectVersion)),
                            cancellationToken);
                    }

                    currentPage = await session.Context.NewPageAsync().WaitAsync(cancellationToken);
                    var codingPage = new TeambitionUploadPage(currentPage, metadataService, pageLogger);
                    progress?.Report(new(taskId.Value, "定位软件编码任务", itemIndex * 24 + 12, command.Items.Count * 24, input.ProjectVersion));
                    await codingPage.NavigateAsync(options.TaskUri, cancellationToken);
                    if (!await codingPage.FindAndOpenTaskAsync(input.ProjectVersion, overviewDesign: false, cancellationToken))
                        throw new InvalidOperationException($"未找到版本号“{input.ProjectVersion}”的软件编码任务。");
                    var codingFiles = new[] { input.SvnChangeFile, input.DebugReportFile, input.ReviewReportFile }
                        .Where(path => path is not null).Cast<string>().Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
                    await codingPage.UploadAndFillAsync(
                        codingFiles, input.ProjectVersion, "软件编码&调试", command.ActualHours,
                        (step, message) => progress?.Report(new(taskId.Value, message, itemIndex * 24 + 12 + step, command.Items.Count * 24, input.ProjectVersion)),
                        cancellationToken);

                    await session.PersistLoginStateAsync(cancellationToken);
                    await executionRepository.SaveStateAsync(taskId, TaskExecutionState.WaitingForManualReview, "请人工核对并切换为审核中", cancellationToken);
                    results.Add(new(input.ProjectVersion, Path.GetFileName(input.OutputDirectory), "等待人工校验",
                        input.ReviewReportFile is null ? "未找到审查报告，已按 Python 规则继续上传必需文件。" : null));
                }
                catch (OperationCanceledException)
                {
                    if (taskId is not null)
                        await SaveCancelledBestEffortAsync(taskId);
                    throw;
                }
                catch (Exception ex) when (ex is PlaywrightException or IOException or UnauthorizedAccessException or InvalidOperationException)
                {
                    var projectVersion = input?.ProjectVersion ?? "未知版本";
                    var diagnosticTaskId = taskId?.Value ?? $"upload:input:{itemIndex + 1}";
                    var diagnostic = await diagnostics.CaptureAsync(currentPage, "上传任务", diagnosticTaskId, ex, UploadSelectors, 0, cancellationToken);
                    logger.LogError(ex, "Upload failed for {ProjectVersion}; diagnostic={Diagnostic}.", projectVersion, diagnostic);
                    if (taskId is not null)
                        await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Failed, ex.Message, cancellationToken);
                    results.Add(new(projectVersion, Path.GetFileName(command.Items[itemIndex]), "失败", ex.Message));
                    return new(false, "UPLOAD_AUTOMATION_FAILED", $"项目 {projectVersion} 上传失败：{ex.Message}", results);
                }
            }

            manualReviewSessions.KeepAlive(session);
            keepForManualReview = true;
            return new(true, null, "自动填写已完成。请在保留的浏览器页面核对内容，将任务状态切换为“审核中”后关闭浏览器；现在可以继续添加下一批上传。", results, WaitingForManualReview: true);
        }
        finally
        {
            if (!keepForManualReview)
                await session.DisposeAsync();
        }
    }

    private async Task SaveCancelledBestEffortAsync(TaskId taskId)
    {
        try { await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Cancelled, "用户取消", CancellationToken.None); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { logger.LogWarning(ex, "Could not persist cancellation for {TaskId}.", taskId.Value); }
    }

    private static readonly string[] UploadSelectors =
    [
        TeambitionSelectors.Subject, ".file-name__vGWn__detail", "div[class*='folder-container']",
        "button[name='plus-o-fill']", ".rtf-field-wrapper__J7Kg__detail.previewable"
    ];
}
