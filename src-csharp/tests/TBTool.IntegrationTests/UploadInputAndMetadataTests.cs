using System.Security.Cryptography;
using System.Text;
using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class UploadInputAndMetadataTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "tbtool-upload-tests", Guid.NewGuid().ToString("N"));

    [Fact]
    public async Task ScanAsync_RecursivelyFindsPythonUploadFiles()
    {
        var output = Path.Combine(_root, "项目1-YH61363-1.0-A", "输出文件");
        var nested = Path.Combine(output, "nested");
        Directory.CreateDirectory(nested);
        await File.WriteAllTextAsync(Path.Combine(output, "61363-1.0-软件概要设计文档.docx"), "design");
        await File.WriteAllTextAsync(Path.Combine(nested, "61363-1.0-SVN路径&软件变更说明.xlsx"), "svn");
        await File.WriteAllTextAsync(Path.Combine(nested, "61363-1.0-软件调试报告.docx"), "debug");

        var result = await new UploadInputScanner().ScanAsync(output, CancellationToken.None);

        Assert.Equal("61363-1.0-A", result.ProjectVersion);
        Assert.True(result.HasRequiredCodingFiles);
        Assert.Null(result.ReviewReportFile);
    }

    [Fact]
    public async Task ScanAsync_RejectsMissingRequiredCodingFile()
    {
        var output = Path.Combine(_root, "项目1-YH61363-1.0-A", "输出文件");
        Directory.CreateDirectory(output);
        await File.WriteAllTextAsync(Path.Combine(output, "61363-1.0-软件调试报告.docx"), "debug");

        var error = await Assert.ThrowsAsync<InvalidOperationException>(() => new UploadInputScanner().ScanAsync(output, CancellationToken.None));

        Assert.Contains("SVN路径&软件变更说明", error.Message, StringComparison.Ordinal);
    }

    [Fact]
    public async Task BuildUploadDescriptionAsync_UsesUppercaseMd5BytesAndPythonDateFormat()
    {
        Directory.CreateDirectory(_root);
        var path = Path.Combine(_root, "report.txt");
        await File.WriteAllTextAsync(path, "abc", Encoding.UTF8);
        var expectedHash = Convert.ToHexString(MD5.HashData(await File.ReadAllBytesAsync(path)));

        var description = await new FileMetadataService().BuildUploadDescriptionAsync([path], CancellationToken.None);

        Assert.Contains("report.txt", description, StringComparison.Ordinal);
        Assert.Contains($"文件大小： {new FileInfo(path).Length} 字节", description, StringComparison.Ordinal);
        Assert.Contains($"哈希值(MD5)： {expectedHash}", description, StringComparison.Ordinal);
        Assert.Matches(@"创建日期： \d{4}年\d{2}月\d{2}日 \d{2}:\d{2}:\d{2}", description);
    }

    public void Dispose()
    {
        if (Directory.Exists(_root))
            Directory.Delete(_root, true);
    }
}
