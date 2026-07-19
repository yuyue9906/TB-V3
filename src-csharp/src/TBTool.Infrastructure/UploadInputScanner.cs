using TBTool.Application;

namespace TBTool.Infrastructure;

public sealed class UploadInputScanner : IUploadInputScanner
{
    public Task<UploadFileSet> ScanAsync(string outputDirectory, CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (!Directory.Exists(outputDirectory))
            throw new DirectoryNotFoundException($"待上传目录不存在：{outputDirectory}");
        var normalized = outputDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (!string.Equals(Path.GetFileName(normalized), "输出文件", StringComparison.Ordinal))
            throw new InvalidOperationException($"仅支持名为“输出文件”的文件夹，当前为“{Path.GetFileName(normalized)}”。");

        var files = Directory.EnumerateFiles(normalized, "*", SearchOption.AllDirectories).ToArray();
        cancellationToken.ThrowIfCancellationRequested();
        var result = TeambitionBusinessRules.ClassifyUploadFiles(normalized, files);
        if (string.IsNullOrWhiteSpace(result.ProjectVersion))
            throw new InvalidOperationException($"无法从路径“{outputDirectory}”解析有效项目版本号。");
        var missing = new List<string>();
        if (result.SvnChangeFile is null) missing.Add("SVN路径&软件变更说明");
        if (result.DebugReportFile is null) missing.Add("软件调试报告");
        if (missing.Count > 0)
            throw new InvalidOperationException($"提交前发现输出文件中缺少{string.Join("、", missing.Select(value => $"“{value}”文件"))}，请补齐后再提交。");
        return Task.FromResult(result);
    }
}
