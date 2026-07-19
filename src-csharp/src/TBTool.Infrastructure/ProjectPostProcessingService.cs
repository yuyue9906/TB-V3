using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;
using DocumentFormat.OpenXml;
using DocumentFormat.OpenXml.Packaging;
using DocumentFormat.OpenXml.Wordprocessing;
using ExcelDataReader;
using TBTool.Application;

namespace TBTool.Infrastructure;

public sealed partial class ProjectPostProcessingService(AppPaths paths) : IProjectPostProcessingService
{
    static ProjectPostProcessingService()
    {
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
    }

    public string CustomerSummaryPath => Path.Combine(paths.LocalDirectory, "cache", "customer_project_summary.xlsx");

    public Task<ProjectPostProcessResult> ProcessAsync(ProjectPostProcessRequest request, CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var warnings = new List<string>();
        var projectDirectory = request.Workspace.ProjectDirectory;

        var customerChineseName = LookupCustomerName(request.ProjectVersion, warnings, cancellationToken);
        if (!string.IsNullOrWhiteSpace(customerChineseName))
            projectDirectory = RenameProjectDirectory(projectDirectory, request.CustomerAbbreviation, customerChineseName, warnings);
        else
            warnings.Add("未从本地客户项目汇总 Excel 匹配到客户中文名；PDF OCR 和钉钉在线回退尚待模型及现场样本验收。");

        var inputDirectory = Path.Combine(projectDirectory, "输入文件");
        var outputDirectory = Path.Combine(projectDirectory, "输出文件");
        var requirement = ReadRequirementData(inputDirectory, cancellationToken);
        var pcb = ExtractPcb(request.VersionFolderText);
        if (string.IsNullOrWhiteSpace(pcb)) pcb = requirement.Pcb;
        if (string.IsNullOrWhiteSpace(pcb)) pcb = "（未识别）";
        var firmware = string.IsNullOrWhiteSpace(requirement.OriginalFirmware)
            ? "（未识别）"
            : requirement.OriginalFirmware;
        var projectNumber = DeriveProjectNumber(projectDirectory);
        var overview = Directory.Exists(outputDirectory)
            ? Directory.EnumerateFiles(outputDirectory, "*.docx", SearchOption.TopDirectoryOnly)
                .FirstOrDefault(path => Path.GetFileName(path).Contains("软件概要设计", StringComparison.Ordinal))
            : null;

        if (overview is null)
        {
            warnings.Add("输出文件中未找到软件概要设计 DOCX，跳过自动填充。");
        }
        else
        {
            AppendOverviewContent(overview, projectNumber, pcb, firmware, cancellationToken);
            warnings.Add("概要设计项目信息已写入；需求表截图尚未嵌入（等待 Office/图片渲染适配器现场验收）。");
        }

        return Task.FromResult(new ProjectPostProcessResult(projectDirectory, customerChineseName, warnings));
    }

    private string? LookupCustomerName(string projectVersion, ICollection<string> warnings, CancellationToken cancellationToken)
    {
        if (!File.Exists(CustomerSummaryPath))
        {
            warnings.Add($"本地客户项目汇总表不存在：{CustomerSummaryPath}");
            return null;
        }

        try
        {
            using var stream = new FileStream(CustomerSummaryPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
            using var reader = ExcelReaderFactory.CreateReader(stream);
            var projectNoMatch = FiveDigitProjectRegex().Match(projectVersion);
            var projectNo = projectNoMatch.Success ? projectNoMatch.Value : projectVersion;

            do
            {
                IReadOnlyList<string>? header = null;
                while (reader.Read())
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    var values = ReadRow(reader);
                    if (header is null && LooksLikeHeader(values))
                    {
                        header = values;
                        continue;
                    }

                    if (header is null || !values.Any(value =>
                            value.Contains(projectVersion, StringComparison.OrdinalIgnoreCase)
                            || value.Contains(projectNo, StringComparison.OrdinalIgnoreCase)))
                        continue;

                    for (var column = 0; column < header.Count; column++)
                    {
                        if (CustomerHeaders.Any(keyword => header[column].Contains(keyword, StringComparison.Ordinal))
                            && column < values.Count
                            && IsProbableChineseName(values[column]))
                            return values[column];
                    }

                    var fallback = values.FirstOrDefault(IsProbableChineseName);
                    if (fallback is not null) return fallback;
                }
            }
            while (reader.NextResult());
        }
        catch (Exception ex) when (IsRecoverableExcelException(ex))
        {
            warnings.Add($"读取本地客户项目汇总表失败：{ex.Message}");
        }

        return null;
    }

    private static RequirementData ReadRequirementData(string inputDirectory, CancellationToken cancellationToken)
    {
        if (!Directory.Exists(inputDirectory)) return new(null, null);
        var path = Directory.EnumerateFiles(inputDirectory, "*.*", SearchOption.TopDirectoryOnly)
            .Where(file => Path.GetExtension(file).Equals(".xls", StringComparison.OrdinalIgnoreCase)
                || Path.GetExtension(file).Equals(".xlsx", StringComparison.OrdinalIgnoreCase))
            .FirstOrDefault(file => Path.GetFileName(file).Contains("需求表", StringComparison.Ordinal));
        if (path is null) return new(null, null);

        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        using var reader = ExcelReaderFactory.CreateReader(stream);
        do
        {
            if (!reader.Name.Contains("需求表", StringComparison.Ordinal))
                continue;

            string? pcb = null;
            string? firmware = null;
            var rowIndex = 0;
            while (rowIndex < 6 && reader.Read())
            {
                cancellationToken.ThrowIfCancellationRequested();
                var values = ReadRow(reader);
                foreach (var text in values)
                {
                    var pcbMatch = PcbCellRegex().Match(text);
                    if (pcb is null && pcbMatch.Success) pcb = pcbMatch.Groups[1].Value.Trim();
                    var firmwareMatches = FirmwareRegex().Matches(text)
                        .Select(match => match.Value)
                        .OrderByDescending(value => value.Length)
                        .ToArray();
                    if (firmware is null && firmwareMatches.Length > 0) firmware = firmwareMatches[0];
                }
                rowIndex++;
            }
            return new(pcb, firmware);
        }
        while (reader.NextResult());

        return new(null, null);
    }

    private static void AppendOverviewContent(
        string path,
        string projectNumber,
        string pcb,
        string firmware,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        using var document = WordprocessingDocument.Open(path, true);
        var mainPart = document.MainDocumentPart
            ?? throw new InvalidOperationException("DOCX 缺少 MainDocumentPart。");
        var documentRoot = mainPart.Document
            ?? throw new InvalidOperationException("DOCX 缺少 Document 根节点。");
        var body = documentRoot.Body ?? documentRoot.AppendChild(new Body());
        body.Append(new Paragraph());
        body.Append(Heading("1  项目介绍"));
        body.Append(LabelParagraph("项目时间：", $"{DateTime.Today.Year}年{DateTime.Today.Month}月{DateTime.Today.Day}日"));
        body.Append(LabelParagraph("项目号：", projectNumber));
        body.Append(LabelParagraph("PCB 号：", pcb));
        body.Append(LabelParagraph("原程序版本（开发）：  ", firmware));
        body.Append(new Paragraph());
        body.Append(Heading("2  规格书变更"));
        mainPart.Document.Save();
    }

    private static Paragraph Heading(string text) => new(
        new ParagraphProperties(new ParagraphStyleId { Val = "Heading1" }),
        new Run(new RunProperties(new Bold()), new Text(text)));

    private static Paragraph LabelParagraph(string label, string value) => new(
        new ParagraphProperties(new Indentation { FirstLine = "480" }),
        new Run(new RunProperties(new Bold()), new Text(label) { Space = SpaceProcessingModeValues.Preserve }),
        new Run(new Text(value) { Space = SpaceProcessingModeValues.Preserve }));

    private static string RenameProjectDirectory(
        string projectDirectory,
        string abbreviation,
        string chineseName,
        ICollection<string> warnings)
    {
        var letters = new string((abbreviation ?? string.Empty).Where(char.IsLetter).ToArray());
        var folderName = Path.GetFileName(projectDirectory);
        if (letters.Length == 0
            || chineseName.Length == 0
            || folderName.Contains(chineseName, StringComparison.Ordinal))
            return projectDirectory;

        var index = folderName.IndexOf(letters, StringComparison.OrdinalIgnoreCase);
        if (index < 0) return projectDirectory;
        var newName = folderName.Insert(index, chineseName);
        var newPath = Path.Combine(Path.GetDirectoryName(projectDirectory)!, newName);
        if (Directory.Exists(newPath))
        {
            warnings.Add($"客户中文名目标目录已存在，未重命名：{newName}");
            return projectDirectory;
        }

        Directory.Move(projectDirectory, newPath);
        return newPath;
    }

    internal static string ExtractPcb(string folderText)
    {
        var match = PcbFolderRegex().Match(folderText ?? string.Empty);
        return match.Success ? match.Groups[1].Value.Trim() : string.Empty;
    }

    internal static string DeriveProjectNumber(string projectDirectory)
    {
        var name = ProjectPrefixRegex().Replace(Path.GetFileName(projectDirectory), string.Empty);
        name = LeadingChineseRegex().Replace(name, string.Empty);
        return name.Split('-')[0].Trim();
    }

    private static IReadOnlyList<string> ReadRow(IExcelDataReader reader) =>
        Enumerable.Range(0, reader.FieldCount)
            .Select(index => Convert.ToString(reader.GetValue(index), CultureInfo.InvariantCulture)?.Trim() ?? string.Empty)
            .ToArray();

    private static bool LooksLikeHeader(IEnumerable<string> values)
    {
        var joined = string.Concat(values);
        return new[] { "项目号", "项目编号", "项目版本", "项目" }.Any(joined.Contains)
            && CustomerHeaders.Any(joined.Contains);
    }

    private static bool IsProbableChineseName(string value) =>
        ChineseNameRegex().IsMatch(value) && !BlockedChineseNames.Contains(value);

    private static bool IsRecoverableExcelException(Exception exception) =>
        exception is IOException or UnauthorizedAccessException or InvalidDataException or InvalidOperationException
        || string.Equals(exception.GetType().Namespace, "ExcelDataReader.Exceptions", StringComparison.Ordinal);

    private static readonly string[] CustomerHeaders =
        ["客户中文名", "客户中文名称", "中文客户名", "客户名称", "客户名", "客户"];

    private static readonly HashSet<string> BlockedChineseNames =
    [
        "项目", "项目号", "客户", "客户名", "客户名称", "中文名", "产品", "型号", "阶段", "状态", "日期",
        "备注", "负责人", "需求", "规格", "确认书", "所有项目", "汇总表", "低压户储", "软件", "硬件"
    ];

    private sealed record RequirementData(string? Pcb, string? OriginalFirmware);

    [GeneratedRegex(@"（PCB[=：]([^）]{1,16})）", RegexOptions.CultureInvariant)]
    private static partial Regex PcbFolderRegex();

    [GeneratedRegex(@"PCB[=：]\s*([A-Za-z0-9.\-]+)", RegexOptions.CultureInvariant)]
    private static partial Regex PcbCellRegex();

    [GeneratedRegex(@"P\d+S?\d*A?-[A-Za-z0-9\-.]+", RegexOptions.CultureInvariant)]
    private static partial Regex FirmwareRegex();

    [GeneratedRegex(@"^项目\d+-", RegexOptions.CultureInvariant)]
    private static partial Regex ProjectPrefixRegex();

    [GeneratedRegex(@"^[\u4e00-\u9fa5]+", RegexOptions.CultureInvariant)]
    private static partial Regex LeadingChineseRegex();

    [GeneratedRegex(@"\d{5}", RegexOptions.CultureInvariant)]
    private static partial Regex FiveDigitProjectRegex();

    [GeneratedRegex(@"^[\u4e00-\u9fa5]{2,8}$", RegexOptions.CultureInvariant)]
    private static partial Regex ChineseNameRegex();
}
