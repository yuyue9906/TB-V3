using System.IO.Compression;
using System.Text;
using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class FileSystemProjectWorkspaceServiceTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "tbtool-workspace-tests", Guid.NewGuid().ToString("N"));

    [Fact]
    public async Task PrepareAsync_CreatesPythonCompatibleStructureAndCopiesTemplates()
    {
        Directory.CreateDirectory(Path.Combine(_root, "项目2-OLD61000-1.0"));
        var templates = Path.Combine(_root, "BMSAutoProSourceFile");
        Directory.CreateDirectory(Path.Combine(templates, "chekList_协议V1.0"));
        Directory.CreateDirectory(Path.Combine(templates, "chekListV1.0"));
        await File.WriteAllTextAsync(Path.Combine(templates, "chekListV1.0", "check.txt"), "ok");
        await CreateDocxAsync(Path.Combine(templates, "xxxxx-x.x-软件概要设计文档.docx"), "xxxxx-x.x-软件概要设计文档");

        var service = new FileSystemProjectWorkspaceService();
        var workspace = await service.PrepareAsync(_root, "YH", "61363-1.0-A", CancellationToken.None);

        Assert.Equal("项目3-YH61363-1.0-A", Path.GetFileName(workspace.ProjectDirectory));
        Assert.True(Directory.Exists(workspace.InputDirectory));
        Assert.True(Directory.Exists(workspace.OutputDirectory));
        Assert.True(Directory.Exists(Path.Combine(workspace.ProjectDirectory, "参考工程")));
        Assert.True(File.Exists(Path.Combine(workspace.ProjectDirectory, "check.txt")));
        Assert.True(File.Exists(Path.Combine(workspace.OutputDirectory, "61363-1.0-A-软件概要设计文档.docx")));
    }

    [Fact]
    public void GetExistingDirectoryNames_DoesNotTreatFilesAsDownloadedProjects()
    {
        Directory.CreateDirectory(_root);
        Directory.CreateDirectory(Path.Combine(_root, "项目1-YH61363-1.0-A"));
        File.WriteAllText(Path.Combine(_root, "61364-1.0-A.txt"), "not a project");

        var names = new FileSystemProjectWorkspaceService().GetExistingDirectoryNames(_root);

        Assert.Contains("项目1-YH61363-1.0-A", names);
        Assert.DoesNotContain("61364-1.0-A.txt", names);
    }

    private static async Task CreateDocxAsync(string path, string text)
    {
        await using var stream = File.Create(path);
        using var archive = new ZipArchive(stream, ZipArchiveMode.Create);
        var entry = archive.CreateEntry("word/document.xml");
        await using var output = entry.Open();
        await output.WriteAsync(Encoding.UTF8.GetBytes($"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"));
    }

    public void Dispose()
    {
        if (Directory.Exists(_root))
            Directory.Delete(_root, true);
    }
}
