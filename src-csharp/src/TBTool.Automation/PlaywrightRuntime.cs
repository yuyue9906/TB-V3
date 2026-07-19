using Microsoft.Playwright;

namespace TBTool.Automation;

public interface IPlaywrightRuntime
{
    Task<IPlaywright> GetAsync(CancellationToken cancellationToken);
}

public sealed class PlaywrightRuntime : IPlaywrightRuntime, IAsyncDisposable
{
    private readonly SemaphoreSlim _gate = new(1, 1);
    private IPlaywright? _playwright;

    public async Task<IPlaywright> GetAsync(CancellationToken cancellationToken)
    {
        if (_playwright is not null)
            return _playwright;

        await _gate.WaitAsync(cancellationToken);
        try
        {
            _playwright ??= await Playwright.CreateAsync().WaitAsync(cancellationToken);
            return _playwright;
        }
        finally
        {
            _gate.Release();
        }
    }

    public ValueTask DisposeAsync()
    {
        _playwright?.Dispose();
        _gate.Dispose();
        return ValueTask.CompletedTask;
    }
}
