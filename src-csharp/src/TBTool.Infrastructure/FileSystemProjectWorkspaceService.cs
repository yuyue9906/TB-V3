using System.IO.Compression;
using System.Text;
using System.Text.RegularExpressions;
using TBTool.Application;

namespace TBTool.Infrastructure;

public sealed partial class FileSystemProjectWorkspaceService : IProjectWorkspaceService
{
    private static readonly string[] Subdirectories = ["参考工程", "工程文件", "输出文件", "输入文件"];
    private static readonly string[] RootTemplateFiles =
    [
        "autoRUN-4.exe", "hasher_V0.0.2.exe", "ModifyBMSConfigPara.exe",
        "ModifyIAROutputFileName.exe", "PCB板信息表.xlsx"
    ];
    private static readonly string[] PlaceholderFiles =
    [
        "xxxxx-x.x-SVN路径&软件变更说明.xlsx", "xxxxx-x.x-程序自检表.xlsx",
        "xxxxx-x.x-软件调试报告.docx", "xxxxx-x.x-软件概要设计文档.docx"
    ];

    public IReadOnlySet<string> GetExistingDirectoryNames(string basePath)
    {
        if (string.IsNullOrWhiteSpace(basePath) || !Directory.Exists(basePath))
            return new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        return Directory.EnumerateDirectories(basePath)
            .Select(Path.GetFileName)
            .Where(name => name is not null)
            .Cast<string>()
            .ToHashSet(StringComparer.OrdinalIgnoreCase);
    }

    public async Task<ProjectWorkspace> PrepareAsync(string basePath, string customerName, string projectVersion, CancellationToken cancellationToken)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(basePath);
        ArgumentException.ThrowIfNullOrWhiteSpace(projectVersion);
        cancellationToken.ThrowIfCancellationRequested();
        Directory.CreateDirectory(basePath);

        var maxIndex = Directory.EnumerateDirectories(basePath)
            .Select(path => ProjectFolderRegex().Match(Path.GetFileName(path)))
            .Where(match => match.Success)
            .Select(match => int.Parse(match.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture))
            .DefaultIfEmpty(0)
            .Max();
        var safeCustomer = SanitizeName(customerName);
        var safeVersion = SanitizeName(projectVersion);
        var projectDirectory = Path.Combine(basePath, $"项目{maxIndex + 1}-{safeCustomer}{safeVersion}");
        Directory.CreateDirectory(projectDirectory);
        foreach (var subdirectory in Subdirectories)
            Directory.CreateDirectory(Path.Combine(projectDirectory, subdirectory));

        var warnings = new List<string>();
        var sourceDirectory = Path.Combine(basePath, "BMSAutoProSourceFile");
        if (!Directory.Exists(sourceDirectory))
        {
            warnings.Add($"模板目录不存在：{sourceDirectory}");
        }
        else
        {
            CopyFlatDirectory(Path.Combine(sourceDirectory, "chekList_协议V1.0"), projectDirectory, warnings, cancellationToken);
            CopyFlatDirectory(Path.Combine(sourceDirectory, "chekListV1.0"), projectDirectory, warnings, cancellationToken);
            foreach (var fileName in RootTemplateFiles)
                CopyIfExists(Path.Combine(sourceDirectory, fileName), Path.Combine(projectDirectory, fileName), warnings, cancellationToken);

            var outputDirectory = Path.Combine(projectDirectory, "输出文件");
            foreach (var fileName in PlaceholderFiles)
            {
                var targetName = fileName.Replace("xxxxx-x.x", projectVersion, StringComparison.Ordinal);
                var targetPath = Path.Combine(outputDirectory, targetName);
                if (CopyIfExists(Path.Combine(sourceDirectory, fileName), targetPath, warnings, cancellationToken)
                    && targetPath.EndsWith(".docx", StringComparison.OrdinalIgnoreCase))
                {
                    var title = Path.GetFileNameWithoutExtension(targetName).Replace("文档", string.Empty, StringComparison.Ordinal);
                    await ReplaceDocxTitleAsync(targetPath, title, warnings, cancellationToken);
                }
            }
        }

        return new ProjectWorkspace(
            projectDirectory,
            Path.Combine(projectDirectory, "输入文件"),
            Path.Combine(projectDirectory, "输出文件"),
            warnings);
    }

    private static string SanitizeName(string value)
    {
        var invalid = Path.GetInvalidFileNameChars().ToHashSet();
        var normalized = new string((value ?? string.Empty).Trim().Where(character => !invalid.Contains(character)).ToArray());
        return string.IsNullOrWhiteSpace(normalized) ? "未知" : normalized;
    }

    private static void CopyFlatDirectory(string source, string target, ICollection<string> warnings, CancellationToken cancellationToken)
    {
        if (!Directory.Exists(source))
        {
            warnings.Add($"模板子目录不存在：{Path.GetFileName(source)}");
            return;
        }
        foreach (var file in Directory.EnumerateFiles(source))
        {
            cancellationToken.ThrowIfCancellationRequested();
            File.Copy(file, Path.Combine(target, Path.GetFileName(file)), true);
        }
    }

    private static bool CopyIfExists(string source, string target, ICollection<string> warnings, CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (!File.Exists(source))
        {
            warnings.Add($"模板文件不存在：{Path.GetFileName(source)}");
            return false;
        }
        File.Copy(source, target, true);
        return true;
    }

    private static async Task ReplaceDocxTitleAsync(string path, string title, ICollection<string> warnings, CancellationToken cancellationToken)
    {
        using (var checkArchive = ZipFile.OpenRead(path))
            if (!checkArchive.Entries.Any(entry => entry.FullName == "word/document.xml"))
            {
                warnings.Add($"非标准 DOCX，未更新标题：{Path.GetFileName(path)}");
                return;
            }

        var placeholders = new[] { "xxxxx-x.x-软件调试报告", "xxxxx-x.x-软件概要设计文档", "xxxxx-x.x-软件概要设计" };
        using var archive = ZipFile.Open(path, ZipArchiveMode.Update);
        foreach (var entry in archive.Entries.Where(entry => entry.FullName.StartsWith("word/", StringComparison.Ordinal) && entry.FullName.EndsWith(".xml", StringComparison.OrdinalIgnoreCase)).ToArray())
        {
            cancellationToken.ThrowIfCancellationRequested();
            string xml;
            await using (var stream = entry.Open())
            using (var reader = new StreamReader(stream, Encoding.UTF8, true, leaveOpen: false))
                xml = await reader.ReadToEndAsync(cancellationToken);
            var updated = placeholders.Aggregate(xml, (current, placeholder) => current.Replace(placeholder, System.Security.SecurityElement.Escape(title), StringComparison.Ordinal));
            if (updated == xml)
                continue;
            entry.Delete();
            var replacement = archive.CreateEntry(entry.FullName, CompressionLevel.Optimal);
            await using var output = replacement.Open();
            await using var writer = new StreamWriter(output, new UTF8Encoding(false));
            await writer.WriteAsync(updated.AsMemory(), cancellationToken);
        }
    }

    [GeneratedRegex(@"^项目(\d+)-", RegexOptions.CultureInvariant)]
    private static partial Regex ProjectFolderRegex();
}
