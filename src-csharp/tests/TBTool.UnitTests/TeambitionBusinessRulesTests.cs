using System.IO;
using TBTool.Application;
using Xunit;

namespace TBTool.UnitTests;

public sealed class TeambitionBusinessRulesTests
{
    [Fact]
    public void BuildDateLabels_MatchesPythonRelativeAndWeekRules()
    {
        var today = new DateOnly(2026, 7, 14);

        Assert.Contains("今天", TeambitionBusinessRules.BuildDateLabels(today, today));
        Assert.Contains("昨天", TeambitionBusinessRules.BuildDateLabels(today.AddDays(-1), today));
        Assert.Contains("下周四", TeambitionBusinessRules.BuildDateLabels(today.AddDays(9), today));
        Assert.Contains("2026-07-23", TeambitionBusinessRules.BuildDateLabels(today.AddDays(9), today));
    }

    [Theory]
    [InlineData("61363-1.0-A 低压户储 7月14日 开发", "7月14日", true)]
    [InlineData("61363-1.0-A 低压户储 概要设计 7月14日", "7月14日", false)]
    [InlineData("61363-1.0-A 高压户储 7月14日", "7月14日", false)]
    [InlineData("61363-1.0-A 低压户储 7月14日", "7月15日", false)]
    public void IsDownloadTaskCandidate_PreservesKeywordExclusionAndDoubleDateCheck(string subject, string timeLabel, bool expected)
    {
        var date = new DateOnly(2026, 7, 14);
        Assert.Equal(expected, TeambitionBusinessRules.IsDownloadTaskCandidate(new(subject, timeLabel), date, date));
    }

    [Fact]
    public void IsDownloadTaskCandidate_AcceptsDateOnlyInSeparateTimeLabelLikeRealTaskDom()
    {
        var date = new DateOnly(2026, 7, 14);
        var candidate = new TaskListCandidate(
            "61363-1.0-A 低压户储",
            "今天",
            "61363-1.0-A 低压户储 今天");

        Assert.True(TeambitionBusinessRules.IsDownloadTaskCandidate(candidate, date, date));
    }

    [Theory]
    [InlineData("61363-1.0-A 低压户储", "61363-1.0-A")]
    [InlineData("abc", "abc")]
    public void ExtractTaskVersion_PreservesPythonFallback(string subject, string expected) =>
        Assert.Equal(expected, TeambitionBusinessRules.ExtractTaskVersion(subject));

    [Theory]
    [InlineData("（PLM）61363-1.0-A（PCB=21887-1.3）", "61363-1.0-A", true)]
    [InlineData("61363-1.0-A（PCB=21887-1.3）", "61363-1.0", false)]
    [InlineData("61363-1.0-A", "61363-1.0-A", false)]
    public void IsExactVersionFolder_RequiresPcbAndExactVersion(string folder, string version, bool expected) =>
        Assert.Equal(expected, TeambitionBusinessRules.IsExactVersionFolder(folder, version));

    [Theory]
    [InlineData("规格书-YH61363-1.0.pdf", "61363-1.0", "YH")]
    [InlineData("规格书-YH61363-1.0-回签.pdf", "61363-1.0", null)]
    [InlineData("普通文件-YH61363-1.0.pdf", "61363-1.0", null)]
    public void ExtractCustomerAbbreviation_MatchesPythonFilenameWalkback(string file, string version, string? expected) =>
        Assert.Equal(expected, TeambitionBusinessRules.ExtractCustomerAbbreviation(file, version));

    [Fact]
    public void ClassifyUploadFiles_PreservesPythonFileSelectionRules()
    {
        var root = Path.Combine("C:\\work", "项目1-YH61363-1.0-A", "输出文件");
        var files = new[]
        {
            Path.Combine(root, "61363-1.0-软件概要设计文档.docx"),
            Path.Combine(root, "61363-1.0-SVN路径&软件变更说明.xlsx"),
            Path.Combine(root, "61363-1.0-软件调试报告.docx"),
            Path.Combine(root, "61363-1.0-审查报告.pdf")
        };

        var result = TeambitionBusinessRules.ClassifyUploadFiles(root, files);

        Assert.Equal("61363-1.0-A", result.ProjectVersion);
        Assert.True(result.HasRequiredCodingFiles);
        Assert.EndsWith("软件概要设计文档.docx", result.OverviewDesignFile, StringComparison.Ordinal);
        Assert.EndsWith("审查报告.pdf", result.ReviewReportFile, StringComparison.Ordinal);
    }

    [Fact]
    public void IsAlreadyDownloaded_UsesDirectoryNameSubstringLikePython() =>
        Assert.True(TeambitionBusinessRules.IsAlreadyDownloaded("61363-1.0-A", ["项目7-立泰LT61363-1.0-A"]));
}
