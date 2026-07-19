using System.Text.Json;
using Microsoft.Extensions.Logging;
using Microsoft.Playwright;
using TBTool.Application;

namespace TBTool.Automation;

public sealed class PlaywrightLoginAutomation(
    IPlaywrightRuntime runtime,
    TeambitionLoginOptions options,
    ILogger<PlaywrightLoginAutomation> logger) : ILoginAutomation
{
    private static readonly string[] UserNameSelectors = [".nav_bar_detail-avatar-username", ".name__avPt"];
    private static readonly (string Selector, string Text)[] LoginUiSelectors =
    [
        (".module-qrcode-login-desc", "继续使用"),
        (".subtitle__2z6P", "登录钉钉项目"),
        (".registry__2YR4.footer__25lD", "注册账号")
    ];

    public async Task<LoginAutomationResult> LoginAsync(IProgress<LoginProgress>? progress, CancellationToken cancellationToken)
    {
        IBrowser? browser = null;
        IPage? page = null;
        try
        {
            var playwright = await runtime.GetAsync(cancellationToken);
            browser = await playwright.Chromium.LaunchAsync(new BrowserTypeLaunchOptions { Headless = options.Headless }).WaitAsync(cancellationToken);
            var context = await browser.NewContextAsync(new BrowserNewContextOptions { ViewportSize = new ViewportSize { Width = 1280, Height = 800 } }).WaitAsync(cancellationToken);
            page = await context.NewPageAsync().WaitAsync(cancellationToken);
            page.SetDefaultTimeout(10_000);
            page.SetDefaultNavigationTimeout(30_000);

            progress?.Report(new LoginProgress("open-browser", "请在弹出的浏览器中完成登录..."));
            await page.GotoAsync(options.LoginUri.AbsoluteUri, new PageGotoOptions { WaitUntil = WaitUntilState.DOMContentLoaded }).WaitAsync(cancellationToken);
            progress?.Report(new LoginProgress("wait-login", "等待用户扫码登录..."));

            var deadline = DateTimeOffset.UtcNow + options.LoginTimeout;
            var sawLoginUi = false;
            string? userName = null;
            var loggedIn = false;

            while (DateTimeOffset.UtcNow < deadline)
            {
                cancellationToken.ThrowIfCancellationRequested();
                if (!browser.IsConnected)
                    return new LoginAutomationResult(false, null, null, "LOGIN_BROWSER_CLOSED", "浏览器已关闭，登录已取消。");

                userName = await TryGetUserNameAsync(page, context, cancellationToken);
                if (!string.IsNullOrWhiteSpace(userName))
                {
                    loggedIn = true;
                    break;
                }

                if (!page.Url.Contains("login", StringComparison.OrdinalIgnoreCase) || await IsMyTasksVisibleAsync(page))
                {
                    loggedIn = true;
                    break;
                }

                var loginUiPresent = await IsLoginUiPresentAsync(page);
                if (loginUiPresent)
                    sawLoginUi = true;
                else if (sawLoginUi)
                {
                    loggedIn = true;
                    break;
                }

                await Task.Delay(options.PollInterval, cancellationToken);
            }

            if (!loggedIn)
                return new LoginAutomationResult(false, null, null, "LOGIN_TIMEOUT", "登录超时，请重新尝试。");

            userName ??= await FindUserNameDuringGracePeriodAsync(page, context, cancellationToken);
            if (string.IsNullOrWhiteSpace(userName))
            {
                try
                {
                    await page.GotoAsync(options.TaskUri.AbsoluteUri, new PageGotoOptions { WaitUntil = WaitUntilState.DOMContentLoaded }).WaitAsync(cancellationToken);
                    userName = await FindUserNameDuringGracePeriodAsync(page, context, cancellationToken);
                }
                catch (PlaywrightException ex)
                {
                    logger.LogDebug(ex, "Unable to navigate to task page while resolving user name.");
                }
            }

            var storageState = await context.StorageStateAsync().WaitAsync(cancellationToken);
            return new LoginAutomationResult(true, string.IsNullOrWhiteSpace(userName) ? "已登录" : userName.Trim(), storageState);
        }
        catch (OperationCanceledException)
        {
            throw;
        }
        catch (PlaywrightException ex)
        {
            await SaveFailureScreenshotAsync(page);
            logger.LogError(ex, "Playwright login failed at {Url}", SanitizeUrl(page?.Url));
            return new LoginAutomationResult(false, null, null, "LOGIN_PLAYWRIGHT_ERROR", "登录页面操作失败，请查看诊断信息后重试。");
        }
        catch (Exception ex)
        {
            await SaveFailureScreenshotAsync(page);
            logger.LogError(ex, "Unexpected login failure at {Url}", SanitizeUrl(page?.Url));
            return new LoginAutomationResult(false, null, null, "LOGIN_UNEXPECTED_ERROR", "登录过程中发生错误，请重试。");
        }
        finally
        {
            if (browser is not null)
            {
                try { await browser.CloseAsync(); }
                catch (PlaywrightException ex) { logger.LogDebug(ex, "Browser already closed after login."); }
            }
        }
    }

    private async Task<string?> FindUserNameDuringGracePeriodAsync(IPage page, IBrowserContext context, CancellationToken cancellationToken)
    {
        var deadline = DateTimeOffset.UtcNow + options.UserNameGracePeriod;
        while (DateTimeOffset.UtcNow < deadline)
        {
            var value = await TryGetUserNameAsync(page, context, cancellationToken);
            if (!string.IsNullOrWhiteSpace(value))
                return value;
            await Task.Delay(TimeSpan.FromMilliseconds(300), cancellationToken);
        }
        return null;
    }

    private async Task<string?> TryGetUserNameAsync(IPage page, IBrowserContext context, CancellationToken cancellationToken)
    {
        foreach (var selector in UserNameSelectors)
        {
            try
            {
                var locator = page.Locator(selector).First;
                if (await locator.CountAsync().WaitAsync(cancellationToken) == 0)
                    continue;
                var value = (await locator.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
                if (value.Length > 0)
                    return value;
            }
            catch (PlaywrightException) { }
        }

        foreach (var uri in options.UserApiUris)
        {
            try
            {
                var response = await context.APIRequest.GetAsync(uri.AbsoluteUri, new APIRequestContextOptions { Timeout = 8_000 }).WaitAsync(cancellationToken);
                if (!response.Ok)
                    continue;
                var text = await response.TextAsync().WaitAsync(cancellationToken);
                using var document = JsonDocument.Parse(text);
                var value = ExtractUserName(document.RootElement);
                if (!string.IsNullOrWhiteSpace(value))
                    return value;
            }
            catch (Exception ex) when (ex is PlaywrightException or JsonException)
            {
                logger.LogDebug(ex, "User API did not provide a usable user name.");
            }
        }
        return null;
    }

    private static string? ExtractUserName(JsonElement root)
    {
        foreach (var property in new[] { "name", "username", "displayName", "nickname" })
            if (root.TryGetProperty(property, out var value) && value.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(value.GetString()))
                return value.GetString()!.Trim();

        if (root.TryGetProperty("profile", out var profile) && profile.ValueKind == JsonValueKind.Object && profile.TryGetProperty("name", out var profileName) && profileName.ValueKind == JsonValueKind.String)
            return profileName.GetString()?.Trim();
        return null;
    }

    private static async Task<bool> IsMyTasksVisibleAsync(IPage page)
    {
        try { return await page.GetByText("我的任务", new PageGetByTextOptions { Exact = true }).First.IsVisibleAsync(); }
        catch (PlaywrightException) { return false; }
    }

    private static async Task<bool> IsLoginUiPresentAsync(IPage page)
    {
        foreach (var (selector, text) in LoginUiSelectors)
        {
            try
            {
                var locator = page.Locator(selector).Filter(new LocatorFilterOptions { HasText = text }).First;
                if (await locator.CountAsync() > 0 && await locator.IsVisibleAsync())
                    return true;
            }
            catch (PlaywrightException) { }
        }
        return false;
    }

    private async Task SaveFailureScreenshotAsync(IPage? page)
    {
        if (page is null)
            return;
        try
        {
            Directory.CreateDirectory(options.DiagnosticDirectory);
            var path = Path.Combine(options.DiagnosticDirectory, $"login_{DateTimeOffset.UtcNow:yyyyMMdd_HHmmss}.png");
            await page.ScreenshotAsync(new PageScreenshotOptions { Path = path, FullPage = false });
        }
        catch (Exception ex) when (ex is PlaywrightException or IOException or UnauthorizedAccessException)
        {
            logger.LogDebug(ex, "Unable to save login screenshot.");
        }
    }

    private static string SanitizeUrl(string? url)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri))
            return "unknown";
        return uri.GetLeftPart(UriPartial.Authority) + uri.AbsolutePath;
    }
}
