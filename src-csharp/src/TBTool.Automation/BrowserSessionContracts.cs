using Microsoft.Playwright;

namespace TBTool.Automation;

public static class BrowserSessionErrorCodes
{
    public const string LoginStateMissing = "LOGIN_STATE_MISSING";
    public const string LoginStateInvalid = "LOGIN_STATE_INVALID";
    public const string LoginStateExpired = "LOGIN_STATE_EXPIRED";
    public const string BrowserClosed = "SESSION_BROWSER_CLOSED";
    public const string NavigationFailed = "SESSION_NAVIGATION_FAILED";
    public const string UnexpectedFailure = "SESSION_UNEXPECTED_FAILURE";
}

public sealed record BrowserSessionRequest(bool AcceptDownloads = false);

public sealed record BrowserSessionOpenResult(
    bool Succeeded,
    ITeambitionBrowserSession? Session,
    string? ErrorCode = null,
    string? UserMessage = null)
{
    public static BrowserSessionOpenResult Success(ITeambitionBrowserSession session) => new(true, session);
    public static BrowserSessionOpenResult Failure(string errorCode, string userMessage) => new(false, null, errorCode, userMessage);
}

public interface ITeambitionBrowserSessionManager
{
    Task<BrowserSessionOpenResult> OpenAsync(BrowserSessionRequest request, CancellationToken cancellationToken);
}

public interface ITeambitionBrowserSession : IAsyncDisposable
{
    string UserName { get; }
    IBrowser Browser { get; }
    IBrowserContext Context { get; }
    IPage Page { get; }
    bool IsConnected { get; }
    Task PersistLoginStateAsync(CancellationToken cancellationToken);
}
