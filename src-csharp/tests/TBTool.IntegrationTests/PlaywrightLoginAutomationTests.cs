using System.Net;
using System.Net.Sockets;
using System.Text;
using Microsoft.Extensions.Logging.Abstractions;
using TBTool.Automation;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class PlaywrightLoginAutomationTests
{
    [Fact]
    public async Task Login_detects_redirect_user_name_and_storage_state()
    {
        await using var server = new FakeTeambitionServer();
        await using var runtime = new PlaywrightRuntime();
        var options = new TeambitionLoginOptions
        {
            Headless = true,
            LoginUri = new Uri(server.BaseUri, "login"),
            TaskUri = new Uri(server.BaseUri, "task"),
            UserApiUris = [new Uri(server.BaseUri, "api/users/me")],
            LoginTimeout = TimeSpan.FromSeconds(8),
            PollInterval = TimeSpan.FromMilliseconds(100),
            UserNameGracePeriod = TimeSpan.FromSeconds(1),
            DiagnosticDirectory = Path.Combine(Path.GetTempPath(), "TBToolTests", "login-diagnostics")
        };
        var automation = new PlaywrightLoginAutomation(runtime, options, NullLogger<PlaywrightLoginAutomation>.Instance);

        var result = await automation.LoginAsync(null, CancellationToken.None);

        Assert.True(result.Succeeded, result.UserMessage);
        Assert.Equal("测试用户", result.UserName);
        Assert.Contains("session", result.StorageStateJson, StringComparison.Ordinal);
    }

    private sealed class FakeTeambitionServer : IAsyncDisposable
    {
        private readonly TcpListener _listener = new(IPAddress.Loopback, 0);
        private readonly CancellationTokenSource _cancellation = new();
        private readonly Task _serverTask;

        public FakeTeambitionServer()
        {
            _listener.Start();
            var port = ((IPEndPoint)_listener.LocalEndpoint).Port;
            BaseUri = new Uri($"http://127.0.0.1:{port}/");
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
                    _ = Task.Run(() => HandleAsync(client));
                }
                catch (OperationCanceledException) { break; }
                catch (ObjectDisposedException) { break; }
            }
        }

        private static async Task HandleAsync(TcpClient client)
        {
            using (client)
            await using (var stream = client.GetStream())
            {
                using var reader = new StreamReader(stream, Encoding.ASCII, false, 1024, true);
                var requestLine = await reader.ReadLineAsync() ?? string.Empty;
                var cookie = string.Empty;
                string? line;
                while (!string.IsNullOrEmpty(line = await reader.ReadLineAsync()))
                    if (line.StartsWith("Cookie:", StringComparison.OrdinalIgnoreCase))
                        cookie = line;

                var path = requestLine.Split(' ', StringSplitOptions.RemoveEmptyEntries).ElementAtOrDefault(1) ?? "/";
                var (status, contentType, body) = path switch
                {
                    "/login" => ("200 OK", "text/html; charset=utf-8", "<html><body><div class='module-qrcode-login-desc'>继续使用</div><script>setTimeout(()=>{document.cookie='session=ok; path=/';location.href='/task';},300);</script></body></html>"),
                    "/task" => ("200 OK", "text/html; charset=utf-8", "<html><body><div class='nav_bar_detail-avatar-username'>测试用户</div><div>我的任务</div></body></html>"),
                    "/api/users/me" when cookie.Contains("session=ok", StringComparison.Ordinal) => ("200 OK", "application/json; charset=utf-8", "{\"name\":\"测试用户\"}"),
                    "/api/users/me" => ("401 Unauthorized", "application/json; charset=utf-8", "{}"),
                    _ => ("404 Not Found", "text/plain; charset=utf-8", "not found")
                };

                var payload = Encoding.UTF8.GetBytes(body);
                var headers = Encoding.ASCII.GetBytes($"HTTP/1.1 {status}\r\nContent-Type: {contentType}\r\nContent-Length: {payload.Length}\r\nConnection: close\r\n\r\n");
                await stream.WriteAsync(headers);
                await stream.WriteAsync(payload);
            }
        }

        public async ValueTask DisposeAsync()
        {
            await _cancellation.CancelAsync();
            _listener.Stop();
            try { await _serverTask; }
            catch (OperationCanceledException) { }
            _cancellation.Dispose();
        }
    }
}
