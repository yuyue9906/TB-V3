using TBTool.Application;
using Xunit;

namespace TBTool.UnitTests;

public sealed class LoginUseCaseTests
{
    [Fact]
    public async Task Successful_login_saves_encrypted_state_through_store_port()
    {
        var store = new InMemoryLoginStateStore();
        var useCase = new LoginUseCase(new SuccessfulLoginAutomation(), store);

        var result = await useCase.ExecuteAsync(null, CancellationToken.None);

        Assert.True(result.Succeeded);
        Assert.Equal("测试用户", result.UserName);
        Assert.NotNull(store.Value);
        Assert.Equal("storage-json", store.Value.StorageStateJson);
    }

    [Fact]
    public async Task Failed_login_does_not_persist_state()
    {
        var store = new InMemoryLoginStateStore();
        var useCase = new LoginUseCase(new FailedLoginAutomation(), store);

        var result = await useCase.ExecuteAsync(null, CancellationToken.None);

        Assert.False(result.Succeeded);
        Assert.Null(store.Value);
        Assert.Equal("LOGIN_TIMEOUT", result.ErrorCode);
    }

    private sealed class SuccessfulLoginAutomation : ILoginAutomation
    {
        public Task<LoginAutomationResult> LoginAsync(IProgress<LoginProgress>? progress, CancellationToken cancellationToken) =>
            Task.FromResult(new LoginAutomationResult(true, "测试用户", "storage-json"));
    }

    private sealed class FailedLoginAutomation : ILoginAutomation
    {
        public Task<LoginAutomationResult> LoginAsync(IProgress<LoginProgress>? progress, CancellationToken cancellationToken) =>
            Task.FromResult(new LoginAutomationResult(false, null, null, "LOGIN_TIMEOUT", "登录超时"));
    }

    private sealed class InMemoryLoginStateStore : ISecureLoginStateStore
    {
        public StoredLoginState? Value { get; private set; }
        public Task SaveAsync(StoredLoginState state, CancellationToken cancellationToken) { Value = state; return Task.CompletedTask; }
        public Task<StoredLoginState?> LoadAsync(CancellationToken cancellationToken) => Task.FromResult(Value);
        public Task ClearAsync(CancellationToken cancellationToken) { Value = null; return Task.CompletedTask; }
    }
}
