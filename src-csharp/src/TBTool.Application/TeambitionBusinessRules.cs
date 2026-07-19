using System.Globalization;
using System.Text.RegularExpressions;

namespace TBTool.Application;

public sealed record TaskListCandidate(string Subject, string TimeLabel, string? ItemText = null);

public sealed record UploadFileSet(
    string OutputDirectory,
    string ProjectVersion,
    string? OverviewDesignFile,
    string? SvnChangeFile,
    string? DebugReportFile,
    string? ReviewReportFile)
{
    public bool HasRequiredCodingFiles => SvnChangeFile is not null && DebugReportFile is not null;
}

public static partial class TeambitionBusinessRules
{
    public static IReadOnlyList<string> RequiredTaskKeywords { get; } = ["低压户储"];
    public static IReadOnlyList<string> ExcludedTaskKeywords { get; } = ["激活", "变更1-", "变更2-", "软件需求分析", "概要设计"];
    public static IReadOnlySet<string> ReviewReportExtensions { get; } =
        new HashSet<string>([".doc", ".docx", ".pdf", ".md", ".xls", ".xlsx"], StringComparer.OrdinalIgnoreCase);

    public static IReadOnlyList<string> BuildDateLabels(DateOnly targetDate, DateOnly today)
    {
        var labels = new HashSet<string>(StringComparer.Ordinal)
        {
            $"{targetDate.Month}月{targetDate.Day}日",
            targetDate.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture)
        };

        var dayDifference = targetDate.DayNumber - today.DayNumber;
        var relativeLabel = dayDifference switch
        {
            0 => "今天",
            -1 => "昨天",
            -2 => "前天",
            1 => "明天",
            2 => "后天",
            _ => null
        };
        if (relativeLabel is not null)
            labels.Add(relativeLabel);

        var weekday = "日一二三四五六"[(int)targetDate.DayOfWeek];
        if (Math.Abs(dayDifference) < 7)
            labels.Add($"周{weekday}");
        if (dayDifference is > -14 and < -1)
            labels.Add($"上周{weekday}");
        if (dayDifference is > 1 and < 14)
            labels.Add($"下周{weekday}");

        return labels.ToArray();
    }

    public static bool IsDownloadTaskCandidate(TaskListCandidate candidate, DateOnly targetDate, DateOnly today)
    {
        if (string.IsNullOrWhiteSpace(candidate.Subject) || string.IsNullOrWhiteSpace(candidate.TimeLabel))
            return false;
        var itemText = string.IsNullOrWhiteSpace(candidate.ItemText)
            ? $"{candidate.Subject} {candidate.TimeLabel}"
            : candidate.ItemText;
        if (RequiredTaskKeywords.Any(keyword => !itemText.Contains(keyword, StringComparison.Ordinal)))
            return false;
        if (ExcludedTaskKeywords.Any(keyword => itemText.Contains(keyword, StringComparison.Ordinal)))
            return false;

        var dateLabels = BuildDateLabels(targetDate, today);
        return dateLabels.Any(label => itemText.Contains(label, StringComparison.Ordinal))
            && dateLabels.Any(label => candidate.TimeLabel.Contains(label, StringComparison.Ordinal));
    }

    public static string ExtractTaskVersion(string subject)
    {
        var trimmed = (subject ?? string.Empty).Trim();
        var match = TaskVersionAtStartRegex().Match(trimmed);
        if (match.Success)
            return match.Groups[1].Value;
        return trimmed[..Math.Min(9, trimmed.Length)];
    }

    public static bool IsAlreadyDownloaded(string projectVersion, IEnumerable<string> existingDirectoryNames) =>
        !string.IsNullOrWhiteSpace(projectVersion)
        && existingDirectoryNames.Any(name => name.Contains(projectVersion, StringComparison.OrdinalIgnoreCase));

    public static string NormalizeVersionFolderName(string folderText)
    {
        var value = (folderText ?? string.Empty).Trim();
        if (value.StartsWith("（PLM）", StringComparison.Ordinal))
            value = value[5..];
        var pcbIndex = value.IndexOf("（PCB", StringComparison.OrdinalIgnoreCase);
        return (pcbIndex >= 0 ? value[..pcbIndex] : value).Trim();
    }

    public static bool IsExactVersionFolder(string folderText, string projectVersion) =>
        folderText.Contains("（PCB", StringComparison.OrdinalIgnoreCase)
        && string.Equals(NormalizeVersionFolderName(folderText), projectVersion?.Trim(), StringComparison.OrdinalIgnoreCase);

    public static string? ExtractCustomerAbbreviation(string fileName, string projectVersion)
    {
        if (string.IsNullOrWhiteSpace(fileName) || string.IsNullOrWhiteSpace(projectVersion))
            return null;
        if (!(fileName.Contains("规格", StringComparison.Ordinal) || fileName.Contains("确认书", StringComparison.Ordinal) || fileName.Contains('规'))
            || fileName.Contains("回签", StringComparison.Ordinal))
            return null;

        var versionPrefix = projectVersion[..Math.Min(5, projectVersion.Length)];
        var versionIndex = fileName.IndexOf(versionPrefix, StringComparison.OrdinalIgnoreCase);
        if (versionIndex <= 0)
            return null;
        var dashIndex = fileName.LastIndexOf('-', versionIndex - 1);
        if (dashIndex < 0 || dashIndex + 1 >= versionIndex)
            return null;
        var value = fileName[(dashIndex + 1)..versionIndex].Trim(' ', '-', '_');
        return value.Length == 0 ? null : value;
    }

    public static string? ExtractUploadProjectVersion(string outputDirectory)
    {
        if (string.IsNullOrWhiteSpace(outputDirectory))
            return null;
        var normalized = outputDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (!string.Equals(Path.GetFileName(normalized), "输出文件", StringComparison.Ordinal))
            return null;
        var parentName = Path.GetFileName(Path.GetDirectoryName(normalized));
        if (string.IsNullOrWhiteSpace(parentName))
            return null;
        var match = UploadProjectVersionRegex().Match(parentName);
        return match.Success ? match.Value : null;
    }

    public static UploadFileSet ClassifyUploadFiles(string outputDirectory, IEnumerable<string> recursiveFiles)
    {
        var files = recursiveFiles.Where(path => !string.IsNullOrWhiteSpace(path)).ToArray();
        string? First(Func<string, bool> predicate) => files.FirstOrDefault(predicate);
        var projectVersion = ExtractUploadProjectVersion(outputDirectory) ?? string.Empty;
        return new UploadFileSet(
            outputDirectory,
            projectVersion,
            First(path => Path.GetExtension(path).Equals(".docx", StringComparison.OrdinalIgnoreCase)
                && Path.GetFileName(path).Contains("软件概要设计文档", StringComparison.Ordinal)),
            First(path => Path.GetFileName(path).Contains("SVN路径&软件变更说明", StringComparison.Ordinal)),
            First(path => Path.GetFileName(path).Contains("软件调试报告", StringComparison.Ordinal)),
            First(path => Path.GetFileName(path).Contains("审查报告", StringComparison.Ordinal)
                && ReviewReportExtensions.Contains(Path.GetExtension(path))));
    }

    [GeneratedRegex("^([A-Z0-9.-]+)", RegexOptions.CultureInvariant)]
    private static partial Regex TaskVersionAtStartRegex();

    [GeneratedRegex(@"\d{5}-\d\.\d(?:-[A-Z])?", RegexOptions.CultureInvariant)]
    private static partial Regex UploadProjectVersionRegex();
}
