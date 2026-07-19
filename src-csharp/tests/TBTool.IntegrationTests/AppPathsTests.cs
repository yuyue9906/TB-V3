using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class AppPathsTests
{
    [Fact]
    public void Create_uses_separate_local_and_roaming_roots()
    {
        var paths = AppPaths.Create("C:\\Program Files\\TBTool", "C:\\Local\\TBTool", "C:\\Roaming\\TBTool");
        Assert.NotEqual(paths.LocalDirectory, paths.RoamingDirectory);
        Assert.StartsWith(paths.LocalDirectory, paths.DatabasePath, StringComparison.OrdinalIgnoreCase);
        Assert.StartsWith(paths.LocalDirectory, paths.UpdateDirectory, StringComparison.OrdinalIgnoreCase);
        Assert.StartsWith(paths.RoamingDirectory, paths.LoginStatePath, StringComparison.OrdinalIgnoreCase);
    }
}
