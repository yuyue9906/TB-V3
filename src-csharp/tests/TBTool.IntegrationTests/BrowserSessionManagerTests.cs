using System.Net;
using System.Net.Sockets;
using System.Text;
using Microsoft.Extensions.Logging.Abstractions;
using TBTool.Application;
using TBTool.Automation;
using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class BrowserSessionManagerTests
{
    [Fact]
    public async Task Dpapi_encrypted_state_opens_authenticated_context_end_to_end()
    {
        var root = Path.Combine(Path.GetTempPath(), "TBToolTests", Guid.NewGuid().ToString("N"));
        try
        {
            await using var server = new SessionValidationServer();
            await using var runtime = new PlaywrightRuntime();
            var paths = AppPaths.Create(root, Path.Combine(root, "local"), Path.Combine(root, "roaming"));
            var store = new DpapiLoginStateStore(paths);
            await store.SaveAsync(new StoredLoginState("DPAPI用户", CreateStorageState("ok"), DateTimeOffset.UtcNow), CancellationToken.None);
            await using var manager = CreateManager(runtime, store, server);

            var result = await manager.OpenAsync(new BrowserSessionRequest(), CancellationToken.None);

            Assert.True(result.Succeeded, result.UserMessage);
            Assert.NotNull(result.Session);
            Assert.Equal("DPAPI用户", result.Session.UserName);
            await result.Session.DisposeAsync();
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, true);
        }
    }

    [Fact]
    public async Task Valid_encrypted_state_creates_authenticated_session_and_can_refresh_state()
    {
        await using var server = new SessionValidationServer();
        await using var runtime = new PlaywrightRuntime();
        var store = new InMemoryStateStore(new StoredLoginState("测试用户", CreateStorageState("ok"), DateTimeOffset.UtcNow));
        await using var manager = CreateManager(runtime, store, server);

        var result = await manager.OpenAsync(new BrowserSessionRequest(AcceptDownloads: true), CancellationToken.None);

        Assert.True(result.Succeeded, result.UserMessage);
        Assert.NotNull(result.Session);
        Assert.Equal("测试用户", result.Session.UserName);
        Assert.True(result.Session.IsConnected);
        Assert.Equal("authenticated", await result.Session.Page.Locator("#state").InnerTextAsync());

        await result.Session.PersistLoginStateAsync(CancellationToken.None);
        Assert.NotNull(store.Value);
        Assert.Contains("session", store.Value.StorageStateJson, StringComparison.Ordinal);

        var browser = result.Session.Browser;
        await result.Session.DisposeAsync();
        Assert.False(browser.IsConnected);
    }

    [Fact]
    public async Task Expired_state_returns_clear_error_and_no_session()
    {
        await using var server = new SessionValidationServer();
        await using var runtime = new PlaywrightRuntime();
        var store = new InMemoryStateStore(new StoredLoginState("测试用户", CreateStorageState("expired"), DateTimeOffset.UtcNow));
        await using var manager = CreateManager(runtime, store, server);

        var result = await manager.OpenAsync(new BrowserSessionRequest(), CancellationToken.None);

        Assert.False(result.Succeeded);
        Assert.Null(result.Session);
        Assert.Equal(BrowserSessionErrorCodes.LoginStateExpired, result.ErrorCode);
        Assert.Contains("失效", result.UserMessage, StringComparison.Ordinal);
    }

    [Fact]
    public async Task Unauthorized_task_response_is_treated_as_expired_login()
    {
        await using var server = new SessionValidationServer(returnUnauthorized: true);
        await using var runtime = new PlaywrightRuntime();
        var store = new InMemoryStateStore(new StoredLoginState("测试用户", CreateStorageState("ok"), DateTimeOffset.UtcNow));
        await using var manager = CreateManager(runtime, store, server);

        var result = await manager.OpenAsync(new BrowserSessionRequest(), CancellationToken.None);

        Assert.False(result.Succeeded);
        Assert.Equal(BrowserSessionErrorCodes.LoginStateExpired, result.ErrorCode);
    }

    [Fact]
    public async Task Missing_state_does_not_start_browser()
    {
        await using var runtime = new PlaywrightRuntime();
        await using var manager = CreateManager(runtime, new InMemoryStateStore(null), null);

        var result = await manager.OpenAsync(new BrowserSessionRequest(), CancellationToken.None);

        Assert.False(result.Succeeded);
        Assert.Equal(BrowserSessionErrorCodes.LoginStateMissing, result.ErrorCode);
    }

    [Fact]
    public async Task Malformed_storage_state_is_rejected_before_browser_start()
    {
        await using var runtime = new PlaywrightRuntime();
        var state = new StoredLoginState("测试用户", "{not-json", DateTimeOffset.UtcNow);
        await using var manager = CreateManager(runtime, new InMemoryStateStore(state), null);

        var result = await manager.OpenAsync(new BrowserSessionRequest(), CancellationToken.None);

        Assert.False(result.Succeeded);
        Assert.Equal(BrowserSessionErrorCodes.LoginStateInvalid, result.ErrorCode);
    }

    [Fact]
    public async Task Disposing_manager_closes_all_active_browsers()
    {
        await using var server = new SessionValidationServer();
        await using var runtime = new PlaywrightRuntime();
        var store = new InMemoryStateStore(new StoredLoginState("测试用户", CreateStorageState("ok"), DateTimeOffset.UtcNow));
        var manager = CreateManager(runtime, store, server);
        var result = await manager.OpenAsync(new BrowserSessionRequest(), CancellationToken.None);
        Assert.NotNull(result.Session);
        var browser = result.Session.Browser;

        await manager.DisposeAsync();

        Assert.False(browser.IsConnected);
        Assert.False(result.Session.IsConnected);
    }

    [Fact]
    public async Task Cancellation_is_propagated_without_creating_session()
    {
        await using var runtime = new PlaywrightRuntime();
        var store = new DelayedStateStore();
        await using var manager = CreateManager(runtime, store, null);
        using var cancellation = new CancellationTokenSource(TimeSpan.FromMilliseconds(100));

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            manager.OpenAsync(new BrowserSessionRequest(), cancellation.Token));
    }

    private static BrowserSessionManager CreateManager(IPlaywrightRuntime runtime, ISecureLoginStateStore store, SessionValidationServer? server)
    {
        var baseUri = server?.BaseUri ?? new Uri("http://127.0.0.1:1/");
        var options = new TeambitionLoginOptions
        {
            Headless = true,
            LoginUri = new Uri(baseUri, "login"),
            TaskUri = new Uri(baseUri, "task"),
            UserApiUris = [],
            SessionValidationDelay = TimeSpan.FromMilliseconds(100),
            SessionNavigationTimeout = TimeSpan.FromSeconds(5),
            SessionActionTimeout = TimeSpan.FromSeconds(2)
        };
        return new BrowserSessionManager(runtime, store, options, NullLogger<BrowserSessionManager>.Instance);
    }

    private static string CreateStorageState(string sessionValue) => $$"""
        {"cookies":[{"name":"session","value":"{{sessionValue}}","domain":"127.0.0.1","path":"/","expires":-1,"httpOnly":false,"secure":false,"sameSite":"Lax"}],"origins":[]}
        """;

    private sealed class InMemoryStateStore(StoredLoginState? value) : ISecureLoginStateStore
    {
        public StoredLoginState? Value { get; private set; } = value;
        public Task SaveAsync(StoredLoginState state, CancellationToken cancellationToken) { cancellationToken.ThrowIfCancellationRequested(); Value = state; return Task.CompletedTask; }
        public Task<StoredLoginState?> LoadAsync(CancellationToken cancellationToken) { cancellationToken.ThrowIfCancellationRequested(); return Task.FromResult(Value); }
        public Task ClearAsync(CancellationToken cancellationToken) { cancellationToken.ThrowIfCancellationRequested(); Value = null; return Task.CompletedTask; }
    }

    private sealed class DelayedStateStore : ISecureLoginStateStore
    {
        public Task SaveAsync(StoredLoginState state, CancellationToken cancellationToken) => Task.CompletedTask;
        public async Task<StoredLoginState?> LoadAsync(CancellationToken cancellationToken) { await Task.Delay(Timeout.InfiniteTimeSpan, cancellationToken); return null; }
        public Task ClearAsync(CancellationToken cancellationToken) => Task.CompletedTask;
    }

    private sealed class SessionValidationServer : IAsyncDisposable
    {
        private readonly TcpListener _listener = new(IPAddress.Loopback, 0);
        private readonly CancellationTokenSource _cancellation = new();
        private readonly Task _serverTask;
        private readonly bool _returnUnauthorized;

        public SessionValidationServer(bool returnUnauthorized = false)
        {
            _returnUnauthorized = returnUnauthorized;
            _listener.Start();
            BaseUri = new Uri($"http://127.0.0.1:{((IPEndPoint)_listener.LocalEndpoint).Port}/");
            _serverTask = Task.Run(ServeAsync);
        }

        public Uri BaseUri { get; }

        private async Task ServeAsync()
        {
            while (!_cancellation.IsCancellationRequested)
            {
                try
                {
                    var client = await _listener.AcceptTcpClientAsync(_cancellation.Token);
                    _ = Task.Run(() => HandleAsync(client), _cancellation.Token);
                }
                catch (OperationCanceledException) { break; }
                catch (ObjectDisposedException) { break; }
            }
        }

        private async Task HandleAsync(TcpClient client)
        {
            using (client)
            await using (var stream = client.GetStream())
            {
                using var reader = new StreamReader(stream, Encoding.ASCII, false, 1024, true);
                var requestLine = await reader.ReadLineAsync() ?? string.Empty;
                var cookie = string.Empty;
                string? line;
                while (!string.IsNullOrEmpty(line = await reader.ReadLineAsync()))
                    if (line.StartsWith("Cookie:", StringComparison.OrdinalIgnoreCase)) cookie = line;

                var path = requestLine.Split(' ', StringSplitOptions.RemoveEmptyEntries).ElementAtOrDefault(1) ?? "/";
                if (path == "/task" && _returnUnauthorized)
                {
                    await WriteResponseAsync(stream, "401 Unauthorized", "text/plain", "unauthorized", string.Empty);
                    return;
                }
                if (path == "/task" && !cookie.Contains("session=ok", StringComparison.Ordinal))
                {
                    await WriteResponseAsync(stream, "302 Found", "text/plain", string.Empty, "Location: /login\r\n");
                    return;
                }

                var (status, contentType, body) = path switch
                {
                    "/task" => ("200 OK", "text/html; charset=utf-8", "<html><body><div id='state'>authenticated</div><div>我的任务</div></body></html>"),
                    "/login" => ("200 OK", "text/html; charset=utf-8", "<html><body><div class='module-qrcode-login-desc'>继续使用</div></body></html>"),
                    _ => ("404 Not Found", "text/plain; charset=utf-8", "not found")
                };
                await WriteResponseAsync(stream, status, contentType, body, string.Empty);
            }
        }

        private static async Task WriteResponseAsync(NetworkStream stream, string status, string contentType, string body, string extraHeaders)
        {
            var payload = Encoding.UTF8.GetBytes(body);
            var headers = Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nContent-Type: {contentType}\r\nContent-Length: {payload.Length}\r\n{extraHeaders}Connection: close\r\n\r\n");
            await stream.WriteAsync(headers);
            await stream.WriteAsync(payload);
        }

        public async ValueTask DisposeAsync()
        {
            await _cancellation.CancelAsync();
            _listener.Stop();
            try { await _serverTask; } catch (OperationCanceledException) { }
            _cancellation.Dispose();
        }
    }
}
