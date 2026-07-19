using System.Collections.Concurrent;
using Microsoft.Extensions.Logging;

namespace TBTool.Automation;

internal sealed class ManualReviewSessionRegistry : IAsyncDisposable
{
    private readonly ILogger<ManualReviewSessionRegistry> _logger;
    private readonly ConcurrentDictionary<Guid, ITeambitionBrowserSession> _sessions = new();
    private readonly CancellationTokenSource _shutdown = new();
    private readonly Task _monitor;

    public ManualReviewSessionRegistry(ILogger<ManualReviewSessionRegistry> logger)
    {
        _logger = logger;
        _monitor = MonitorAsync(_shutdown.Token);
    }

    public void KeepAlive(ITeambitionBrowserSession session)
    {
        var id = Guid.NewGuid();
        if (!_sessions.TryAdd(id, session))
            throw new InvalidOperationException("无法登记人工校验浏览器会话。");
    }

    public async ValueTask DisposeAsync()
    {
        await _shutdown.CancelAsync();
        try { await _monitor; }
        catch (OperationCanceledException) { }
        await DisposeSessionsAsync();
        _shutdown.Dispose();
    }

    private async Task MonitorAsync(CancellationToken cancellationToken)
    {
        try
        {
            while (!cancellationToken.IsCancellationRequested)
            {
                foreach (var pair in _sessions.ToArray())
                {
                    if (pair.Value.IsConnected || !_sessions.TryRemove(pair.Key, out var session))
                        continue;
                    await session.DisposeAsync();
                    _logger.LogInformation("Released closed manual-review browser session {SessionId}.", pair.Key);
                }
                await Task.Delay(TimeSpan.FromSeconds(1), cancellationToken);
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { }
    }

    private async Task DisposeSessionsAsync()
    {
        foreach (var pair in _sessions.ToArray())
            if (_sessions.TryRemove(pair.Key, out var session))
                await session.DisposeAsync();
    }
}
