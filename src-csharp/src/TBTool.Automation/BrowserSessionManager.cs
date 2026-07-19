using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Extensions.Logging;
using Microsoft.Playwright;
using TBTool.Application;

namespace TBTool.Automation;

public sealed class BrowserSessionManager(
    IPlaywrightRuntime runtime,
    ISecureLoginStateStore stateStore,
    TeambitionLoginOptions options,
    ILogger<BrowserSessionManager> logger) : ITeambitionBrowserSessionManager, IAsyncDisposable
{
    private readonly ConcurrentDictionary<Guid, ManagedBrowserSession> _sessions = new();
    private readonly CancellationTokenSource _shutdown = new();
    private int _disposed;

    public async Task<BrowserSessionOpenResult> OpenAsync(BrowserSessionRequest request, CancellationToken cancellationToken)
    {
        ObjectDisposedException.ThrowIf(Volatile.Read(ref _disposed) != 0, this);
        using var linkedCancellation = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken, _shutdown.Token);
        var token = linkedCancellation.Token;
        token.ThrowIfCancellationRequested();

        StoredLoginState? storedState;
        try
        {
            storedState = await stateStore.LoadAsync(token);
        }
        catch (Exception ex) when (ex is CryptographicException or JsonException or IOException or UnauthorizedAccessException)
        {
            logger.LogWarning(ex, "Encrypted login state could not be loaded.");
            return BrowserSessionOpenResult.Failure(BrowserSessionErrorCodes.LoginStateInvalid, "本地登录状态已损坏，请注销后重新登录。");
        }

        if (storedState is null)
            return BrowserSessionOpenResult.Failure(BrowserSessionErrorCodes.LoginStateMissing, "未找到登录凭证，请先完成登录。");

        if (!HasUsableStorageState(storedState.StorageStateJson))
            return BrowserSessionOpenResult.Failure(BrowserSessionErrorCodes.LoginStateInvalid, "本地登录状态无效，请重新登录。");

        IBrowser? browser = null;
        IBrowserContext? context = null;
        try
        {
            var playwright = await runtime.GetAsync(token);
            browser = await playwright.Chromium.LaunchAsync(new BrowserTypeLaunchOptions { Headless = options.Headless }).WaitAsync(token);
            context = await browser.NewContextAsync(new BrowserNewContextOptions
            {
                StorageState = storedState.StorageStateJson,
                AcceptDownloads = request.AcceptDownloads,
                ViewportSize = new ViewportSize { Width = options.SessionViewportWidth, Height = options.SessionViewportHeight }
            }).WaitAsync(token);
            var page = await context.NewPageAsync().WaitAsync(token);
            page.SetDefaultTimeout((float)options.SessionActionTimeout.TotalMilliseconds);
            page.SetDefaultNavigationTimeout((float)options.SessionNavigationTimeout.TotalMilliseconds);

            var response = await page.GotoAsync(options.TaskUri.AbsoluteUri, new PageGotoOptions
            {
                WaitUntil = WaitUntilState.DOMContentLoaded,
                Timeout = (float)options.SessionNavigationTimeout.TotalMilliseconds
            }).WaitAsync(token);
            await Task.Delay(options.SessionValidationDelay, token);

            if (!browser.IsConnected)
            {
                await CloseSafelyAsync(context, browser);
                return BrowserSessionOpenResult.Failure(BrowserSessionErrorCodes.BrowserClosed, "浏览器意外关闭，请重试。");
            }

            if (IsLoginUrl(page.Url) || response?.Status is 401 or 403)
            {
                logger.LogInformation("Stored login state was rejected at {Url}.", SanitizeUrl(page.Url));
                await CloseSafelyAsync(context, browser);
                return BrowserSessionOpenResult.Failure(BrowserSessionErrorCodes.LoginStateExpired, "登录状态已失效，请重新登录。");
            }

            var id = Guid.NewGuid();
            var userName = string.IsNullOrWhiteSpace(storedState.UserName) ? "已登录" : storedState.UserName.Trim();
            var session = new ManagedBrowserSession(id, userName, browser, context, page, stateStore, RemoveSession, logger);
            if (!_sessions.TryAdd(id, session) || Volatile.Read(ref _disposed) != 0)
            {
                await session.DisposeAsync();
                throw new ObjectDisposedException(nameof(BrowserSessionManager));
            }

            browser = null;
            context = null;
            return BrowserSessionOpenResult.Success(session);
        }
        catch (OperationCanceledException)
        {
            await CloseSafelyAsync(context, browser);
            throw;
        }
        catch (PlaywrightException ex)
        {
            await CloseSafelyAsync(context, browser);
            logger.LogWarning(ex, "Unable to create authenticated browser session.");
            return BrowserSessionOpenResult.Failure(BrowserSessionErrorCodes.NavigationFailed, "无法打开 Teambition 页面，请检查网络后重试。");
        }
        catch (Exception ex)
        {
            await CloseSafelyAsync(context, browser);
            logger.LogError(ex, "Unexpected authenticated browser session failure.");
            return BrowserSessionOpenResult.Failure(BrowserSessionErrorCodes.UnexpectedFailure, "浏览器会话初始化失败，请重试。");
        }
    }

    public async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref _disposed, 1) != 0)
            return;
        await _shutdown.CancelAsync();
        foreach (var session in _sessions.Values.ToArray())
            await session.DisposeAsync();
        _shutdown.Dispose();
    }

    private ValueTask RemoveSession(Guid id)
    {
        _sessions.TryRemove(id, out _);
        return ValueTask.CompletedTask;
    }

    private static bool HasUsableStorageState(string? storageStateJson)
    {
        if (string.IsNullOrWhiteSpace(storageStateJson))
            return false;
        try
        {
            using var document = JsonDocument.Parse(storageStateJson);
            if (document.RootElement.ValueKind != JsonValueKind.Object)
                return false;
            var hasCookies = document.RootElement.TryGetProperty("cookies", out var cookies) && cookies.ValueKind == JsonValueKind.Array && cookies.GetArrayLength() > 0;
            var hasOrigins = document.RootElement.TryGetProperty("origins", out var origins) && origins.ValueKind == JsonValueKind.Array && origins.GetArrayLength() > 0;
            return hasCookies || hasOrigins;
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private static bool IsLoginUrl(string? url) =>
        Uri.TryCreate(url, UriKind.Absolute, out var uri) && uri.AbsolutePath.Contains("login", StringComparison.OrdinalIgnoreCase);

    private static string SanitizeUrl(string? url) =>
        Uri.TryCreate(url, UriKind.Absolute, out var uri) ? uri.GetLeftPart(UriPartial.Authority) + uri.AbsolutePath : "unknown";

    private async Task CloseSafelyAsync(IBrowserContext? context, IBrowser? browser)
    {
        if (context is not null)
        {
            try { await context.CloseAsync(); }
            catch (PlaywrightException ex) { logger.LogDebug(ex, "Browser context was already closed."); }
        }
        if (browser is not null)
        {
            try { await browser.CloseAsync(); }
            catch (PlaywrightException ex) { logger.LogDebug(ex, "Browser was already closed."); }
        }
    }

    private sealed class ManagedBrowserSession(
        Guid id,
        string userName,
        IBrowser browser,
        IBrowserContext context,
        IPage page,
        ISecureLoginStateStore stateStore,
        Func<Guid, ValueTask> released,
        ILogger logger) : ITeambitionBrowserSession
    {
        private int _disposed;
        public string UserName { get; } = userName;
        public IBrowser Browser { get; } = browser;
        public IBrowserContext Context { get; } = context;
        public IPage Page { get; } = page;
        public bool IsConnected => Volatile.Read(ref _disposed) == 0
            && Browser.IsConnected
            && Context.Pages.Any(page => !page.IsClosed);

        public async Task PersistLoginStateAsync(CancellationToken cancellationToken)
        {
            ObjectDisposedException.ThrowIf(Volatile.Read(ref _disposed) != 0, this);
            var storageStateJson = await Context.StorageStateAsync().WaitAsync(cancellationToken);
            await stateStore.SaveAsync(new StoredLoginState(UserName, storageStateJson, DateTimeOffset.UtcNow), cancellationToken);
        }

        public async ValueTask DisposeAsync()
        {
            if (Interlocked.Exchange(ref _disposed, 1) != 0)
                return;
            try { await Context.CloseAsync(); }
            catch (PlaywrightException ex) { logger.LogDebug(ex, "Managed browser context was already closed."); }
            try { await Browser.CloseAsync(); }
            catch (PlaywrightException ex) { logger.LogDebug(ex, "Managed browser was already closed."); }
            await released(id);
        }
    }
}
