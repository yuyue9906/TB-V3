using System.Text.Json;
using System.Text.RegularExpressions;
using Microsoft.Extensions.Logging;
using Microsoft.Playwright;

namespace TBTool.Automation;

internal sealed partial class AutomationDiagnosticCollector(TeambitionLoginOptions options, ILogger<AutomationDiagnosticCollector> logger)
{
    public async Task<string?> CaptureAsync(IPage page, string businessStep, string taskId, Exception exception, IReadOnlyList<string>? attemptedSelectors, int retryCount, CancellationToken cancellationToken)
    {
        try
        {
            cancellationToken.ThrowIfCancellationRequested();
            Directory.CreateDirectory(options.DiagnosticDirectory);
            var safeTask = InvalidFileNameRegex().Replace(taskId, "_");
            var prefix = $"{DateTimeOffset.Now:yyyyMMdd-HHmmssfff}-{safeTask}";
            var screenshotPath = Path.Combine(options.DiagnosticDirectory, prefix + ".png");
            var metadataPath = Path.Combine(options.DiagnosticDirectory, prefix + ".json");
            await page.ScreenshotAsync(new PageScreenshotOptions { Path = screenshotPath, FullPage = true }).WaitAsync(cancellationToken);

            var bodyText = string.Empty;
            try { bodyText = await page.Locator("body").InnerTextAsync(new LocatorInnerTextOptions { Timeout = 3000 }).WaitAsync(cancellationToken); }
            catch (PlaywrightException) { }
            bodyText = Redact(bodyText);
            if (bodyText.Length > 4000)
                bodyText = bodyText[..4000];

            var payload = new
            {
                businessStep,
                taskId,
                applicationVersion = typeof(AutomationDiagnosticCollector).Assembly.GetName().Version?.ToString() ?? "unknown",
                url = SanitizeUrl(page.Url),
                pageTextSummary = bodyText,
                playwrightError = Redact(exception.Message),
                attemptedSelectors = attemptedSelectors ?? [],
                retryCount,
                capturedAt = DateTimeOffset.UtcNow
            };
            await File.WriteAllTextAsync(metadataPath, JsonSerializer.Serialize(payload, new JsonSerializerOptions { WriteIndented = true }), cancellationToken);
            return metadataPath;
        }
        catch (Exception captureException) when (captureException is IOException or UnauthorizedAccessException or PlaywrightException)
        {
            logger.LogWarning(captureException, "Failed to write automation diagnostics for {TaskId}.", taskId);
            return null;
        }
    }

    private static string SanitizeUrl(string? url)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri))
            return "unknown";
        return new UriBuilder(uri) { Query = string.Empty, Fragment = string.Empty }.Uri.AbsoluteUri;
    }

    private static string Redact(string? value)
    {
        var text = value ?? string.Empty;
        text = SecretAssignmentRegex().Replace(text, "$1=[REDACTED]");
        text = AuthorizationRegex().Replace(text, "$1 [REDACTED]");
        return LocalPathRegex().Replace(text, "[LOCAL_PATH]");
    }

    [GeneratedRegex(@"(?i)\b(password|passwd|token|cookie|authorization)\s*[:=]\s*[^\s,;]+")]
    private static partial Regex SecretAssignmentRegex();
    [GeneratedRegex(@"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9+/=._-]+")]
    private static partial Regex AuthorizationRegex();
    [GeneratedRegex(@"(?i)\b[A-Z]:\\(?:[^\\\r\n]+\\)*[^\s\r\n]*")]
    private static partial Regex LocalPathRegex();
    [GeneratedRegex(@"[^A-Za-z0-9._-]")]
    private static partial Regex InvalidFileNameRegex();
}
