using TBTool.Application;
using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class DpapiLoginStateStoreTests
{
    [Fact]
    public async Task State_round_trips_and_is_not_stored_as_plaintext()
    {
        var root = Path.Combine(Path.GetTempPath(), "TBToolTests", Guid.NewGuid().ToString("N"));
        try
        {
            var paths = AppPaths.Create(root, Path.Combine(root, "local"), Path.Combine(root, "roaming"));
            var store = new DpapiLoginStateStore(paths);
            var expected = new StoredLoginState("测试用户", "{\"cookies\":[{\"name\":\"secret-cookie\"}]}", DateTimeOffset.UtcNow);

            await store.SaveAsync(expected, CancellationToken.None);
            var raw = await File.ReadAllTextAsync(paths.LoginStatePath);
            var actual = await store.LoadAsync(CancellationToken.None);

            Assert.DoesNotContain("secret-cookie", raw, StringComparison.Ordinal);
            Assert.Equal(expected.UserName, actual?.UserName);
            Assert.Equal(expected.StorageStateJson, actual?.StorageStateJson);

            await store.ClearAsync(CancellationToken.None);
            Assert.False(File.Exists(paths.LoginStatePath));
        }
        finally
        {
            if (Directory.Exists(root))
                Directory.Delete(root, true);
        }
    }
}
