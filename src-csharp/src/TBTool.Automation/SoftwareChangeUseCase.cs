using Microsoft.Extensions.Logging;
using Microsoft.Playwright;
using TBTool.Application;
using TBTool.Domain;

namespace TBTool.Automation;

internal sealed class SoftwareChangeUseCase(
    ITeambitionBrowserSessionManager sessionManager,
    ITaskExecutionRepository executionRepository,
    TeambitionLoginOptions options,
    AutomationDiagnosticCollector diagnostics,
    ManualReviewSessionRegistry manualReviewSessions,
    ILogger<SoftwareChangeUseCase> logger) : ISoftwareChangeUseCase
{
    public async Task<OperationResult> ExecuteAsync(SoftwareChangeCommand command, IProgress<TaskProgress>? progress, CancellationToken cancellationToken)
    {
        if (string.IsNullOrWhiteSpace(command.Title) || string.IsNullOrWhiteSpace(command.ProjectNumber) || string.IsNullOrWhiteSpace(command.Iteration))
            return new(false, "SOFTWARE_CHANGE_INPUT_REQUIRED", "任务标题、项目号和迭代匹配文本均为必填项。");

        var openResult = await sessionManager.OpenAsync(new BrowserSessionRequest(), cancellationToken);
        if (!openResult.Succeeded || openResult.Session is null)
            return new(false, openResult.ErrorCode, openResult.UserMessage);
        var session = openResult.Session;
        var keepForManualReview = false;
        var taskId = new TaskId($"software-change:{Guid.NewGuid():N}");
        try
        {
            await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Running, "正在填写软件变更任务", cancellationToken);
            var changePage = new TeambitionSoftwareChangePage(session.Page);
            await changePage.FillAsync(
                options.ProjectHomeUri,
                command.Title.Trim(),
                session.UserName,
                command.ProjectNumber.Trim(),
                command.Iteration.Trim(),
                (step, message) => progress?.Report(new(taskId.Value, message, step, 12, command.ProjectNumber)),
                cancellationToken);
            await session.PersistLoginStateAsync(cancellationToken);
            await executionRepository.SaveStateAsync(taskId, TaskExecutionState.WaitingForManualReview, "表单已填好，等待人工确认创建", cancellationToken);
            manualReviewSessions.KeepAlive(session);
            keepForManualReview = true;
            return new(true, null, "软件变更表单已填写完成。请在浏览器中核对并手动完成最终创建，然后关闭浏览器。",
                [new(command.ProjectNumber, command.Title, "等待人工确认")], WaitingForManualReview: true);
        }
        catch (OperationCanceledException)
        {
            try { await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Cancelled, "用户取消", CancellationToken.None); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { logger.LogWarning(ex, "Could not persist cancellation for {TaskId}.", taskId.Value); }
            throw;
        }
        catch (Exception ex) when (ex is PlaywrightException or IOException or UnauthorizedAccessException or InvalidOperationException)
        {
            var diagnostic = await diagnostics.CaptureAsync(session.Page, "软件变更表单", taskId.Value, ex, ChangeSelectors, 0, cancellationToken);
            logger.LogError(ex, "Software-change automation failed; diagnostic={Diagnostic}.", diagnostic);
            await executionRepository.SaveStateAsync(taskId, TaskExecutionState.Failed, ex.Message, cancellationToken);
            return new(false, "SOFTWARE_CHANGE_AUTOMATION_FAILED", $"软件变更表单填写失败：{ex.Message}");
        }
        finally
        {
            if (!keepForManualReview)
                await session.DisposeAsync();
        }
    }

    private static readonly string[] ChangeSelectors =
    [
        "li.nav_bar_detail-tool-create-entry", "li[role='menuitem']:has-text('任务')",
        "textarea[placeholder*='输入标题']", "text=待认领", "text=设置截止时间",
        "text=选择项目", "text=不放入项目", "div[data-role='item']:has-text('类型')", "div[data-role='item']:has-text('迭代')"
    ];
}
