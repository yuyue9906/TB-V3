using DocumentFormat.OpenXml.Packaging;
using S = DocumentFormat.OpenXml.Spreadsheet;
using W = DocumentFormat.OpenXml.Wordprocessing;
using TBTool.Application;
using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class ProjectPostProcessingServiceTests : IDisposable
{
    private readonly string _root = Path.Combine(
        Path.GetTempPath(),
        "tbtool-postprocess-tests",
        Guid.NewGuid().ToString("N"));

    [Fact]
    public async Task ProcessAsync_ResolvesCustomerReadsExcelRenamesFolderAndFillsDocx()
    {
        var paths = AppPaths.Create(_root, Path.Combine(_root, "local"), Path.Combine(_root, "roaming"));
        paths.EnsureCreated();
        var service = new ProjectPostProcessingService(paths);
        Directory.CreateDirectory(Path.GetDirectoryName(service.CustomerSummaryPath)!);
        CreateXlsx(service.CustomerSummaryPath, "项目汇总",
        [
            ["项目号", "客户名称"],
            ["61363-1.0-A", "立泰"]
        ]);

        var project = Path.Combine(_root, "项目1-YH61363-1.0-A");
        var input = Path.Combine(project, "输入文件");
        var output = Path.Combine(project, "输出文件");
        Directory.CreateDirectory(input);
        Directory.CreateDirectory(output);
        CreateXlsx(Path.Combine(input, "61363-需求表.xlsx"), "需求表",
        [
            ["PCB=99999-1.0"],
            ["基于软件 P16S200A-LT51298L20BW-IOB-1.5 开发"]
        ]);
        var overview = Path.Combine(output, "61363-1.0-A-软件概要设计文档.docx");
        CreateDocx(overview);
        var workspace = new ProjectWorkspace(project, input, output, []);

        var result = await service.ProcessAsync(
            new(workspace, "YH", "61363-1.0-A", "61363-1.0-A"),
            CancellationToken.None);

        Assert.Equal("立泰", result.CustomerChineseName);
        Assert.Contains("立泰YH61363-1.0-A", result.ProjectDirectory, StringComparison.Ordinal);
        var renamedDocx = Path.Combine(result.ProjectDirectory, "输出文件", Path.GetFileName(overview));
        using var document = WordprocessingDocument.Open(renamedDocx, false);
        var body = document.MainDocumentPart?.Document?.Body
            ?? throw new InvalidOperationException("测试 DOCX 缺少正文节点。");
        var text = body.InnerText;
        Assert.Contains("1  项目介绍", text, StringComparison.Ordinal);
        Assert.Contains("项目号：YH61363", text, StringComparison.Ordinal);
        Assert.Contains("PCB 号：99999-1.0", text, StringComparison.Ordinal);
        Assert.Contains("原程序版本（开发）：  P16S200A-LT51298L20BW-IOB-1.5", text, StringComparison.Ordinal);
    }

    [Theory]
    [InlineData("（PLM）1363-1.0（PCB=21887-1.3）", "21887-1.3")]
    [InlineData("61363-1.0", "")]
    public void ExtractPcb_MatchesPythonFullWidthFolderRule(string text, string expected) =>
        Assert.Equal(expected, ProjectPostProcessingService.ExtractPcb(text));

    private static void CreateXlsx(string path, string sheetName, IReadOnlyList<IReadOnlyList<string>> rows)
    {
        using var document = SpreadsheetDocument.Create(path, DocumentFormat.OpenXml.SpreadsheetDocumentType.Workbook);
        var workbookPart = document.AddWorkbookPart();
        workbookPart.Workbook = new S.Workbook();
        var worksheetPart = workbookPart.AddNewPart<WorksheetPart>();
        var sheetData = new S.SheetData();
        worksheetPart.Worksheet = new S.Worksheet(sheetData);
        var sheets = workbookPart.Workbook.AppendChild(new S.Sheets());
        sheets.Append(new S.Sheet
        {
            Id = workbookPart.GetIdOfPart(worksheetPart),
            SheetId = 1,
            Name = sheetName
        });

        foreach (var values in rows)
        {
            var row = new S.Row();
            foreach (var value in values)
            {
                row.Append(new S.Cell
                {
                    DataType = S.CellValues.InlineString,
                    InlineString = new S.InlineString(new S.Text(value))
                });
            }
            sheetData.Append(row);
        }
        workbookPart.Workbook.Save();
    }

    private static void CreateDocx(string path)
    {
        using var document = WordprocessingDocument.Create(
            path,
            DocumentFormat.OpenXml.WordprocessingDocumentType.Document);
        var main = document.AddMainDocumentPart();
        main.Document = new W.Document(new W.Body(new W.Paragraph(new W.Run(new W.Text("模板正文")))));
        main.Document.Save();
    }

    public void Dispose()
    {
        if (Directory.Exists(_root)) Directory.Delete(_root, true);
    }
}
