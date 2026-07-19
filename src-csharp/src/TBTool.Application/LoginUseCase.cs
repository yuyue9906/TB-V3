namespace TBTool.Application;

public sealed class LoginUseCase(ILoginAutomation automation, ISecureLoginStateStore stateStore) : ILoginUseCase
{
    public async Task<LoginResult> ExecuteAsync(IProgress<LoginProgress>? progress, CancellationToken cancellationToken)
    {
        var result = await automation.LoginAsync(progress, cancellationToken);
        if (!result.Succeeded || string.IsNullOrWhiteSpace(result.StorageStateJson))
            return new LoginResult(false, result.UserName, result.ErrorCode, result.UserMessage);

        var userName = string.IsNullOrWhiteSpace(result.UserName) ? "已登录" : result.UserName.Trim();
        progress?.Report(new LoginProgress("save-state", "检测到登录成功，正在安全保存登录态..."));
        await stateStore.SaveAsync(new StoredLoginState(userName, result.StorageStateJson, DateTimeOffset.UtcNow), cancellationToken);
        return new LoginResult(true, userName);
    }

    public Task<StoredLoginState?> GetCurrentAsync(CancellationToken cancellationToken) =>
        stateStore.LoadAsync(cancellationToken);

    public Task LogoutAsync(CancellationToken cancellationToken) =>
        stateStore.ClearAsync(cancellationToken);
}
