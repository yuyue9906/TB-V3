using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using TBTool.Application;

namespace TBTool.Infrastructure;

public sealed class DpapiLoginStateStore(AppPaths paths) : ISecureLoginStateStore
{
    private static readonly byte[] Entropy = Encoding.UTF8.GetBytes("TBTool.LoginState.v1");

    public async Task SaveAsync(StoredLoginState state, CancellationToken cancellationToken)
    {
        paths.EnsureCreated();
        var plaintext = JsonSerializer.SerializeToUtf8Bytes(state);
        var encrypted = ProtectedData.Protect(plaintext, Entropy, DataProtectionScope.CurrentUser);
        var tempPath = paths.LoginStatePath + ".tmp";
        await File.WriteAllBytesAsync(tempPath, encrypted, cancellationToken);
        File.Move(tempPath, paths.LoginStatePath, true);
    }

    public async Task<StoredLoginState?> LoadAsync(CancellationToken cancellationToken)
    {
        if (!File.Exists(paths.LoginStatePath))
            return null;

        var encrypted = await File.ReadAllBytesAsync(paths.LoginStatePath, cancellationToken);
        if (encrypted.Length == 0)
            return null;

        var plaintext = ProtectedData.Unprotect(encrypted, Entropy, DataProtectionScope.CurrentUser);
        return JsonSerializer.Deserialize<StoredLoginState>(plaintext);
    }

    public Task ClearAsync(CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (File.Exists(paths.LoginStatePath))
            File.Delete(paths.LoginStatePath);
        return Task.CompletedTask;
    }
}
