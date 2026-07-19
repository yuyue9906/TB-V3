using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class SqliteTaskExecutionRepositoryTests
{
    [Fact]
    public async Task Initialize_creates_non_empty_database_file()
    {
        var root = Path.Combine(Path.GetTempPath(), "TBToolTests", Guid.NewGuid().ToString("N"));
        try
        {
            var paths = AppPaths.Create(root, Path.Combine(root, "local"), Path.Combine(root, "roaming"));
            var repository = new SqliteTaskExecutionRepository(paths);

            await repository.InitializeAsync(CancellationToken.None);

            Assert.True(File.Exists(paths.DatabasePath));
            Assert.True(new FileInfo(paths.DatabasePath).Length > 0);
        }
        finally
        {
            if (Directory.Exists(root))
                Directory.Delete(root, true);
        }
    }
}
