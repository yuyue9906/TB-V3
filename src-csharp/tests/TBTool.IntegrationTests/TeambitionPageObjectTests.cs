using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Playwright;
using TBTool.Automation;
using TBTool.Infrastructure;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class TeambitionPageObjectTests
{
    [Fact]
    public async Task DownloadAndUploadPageObjects_PreservePythonMatchingBranches()
    {
        await using var runtime = new PlaywrightRuntime();
        var playwright = await runtime.GetAsync(CancellationToken.None);
        await using var browser = await playwright.Chromium.LaunchAsync(new BrowserTypeLaunchOptions { Headless = true });
        var page = await browser.NewPageAsync();
        var taskPage = new TeambitionTaskPage(page, NullLogger<TeambitionTaskPage>.Instance);
        var date = DateOnly.FromDateTime(DateTime.Today);
        var dateText = $"{date.Month}月{date.Day}日";
        await page.SetContentAsync($$"""
            <div class="task-item_O3qTe"><span data-role="time-label">{{dateText}}</span><span class="subject_cFkCV">61363-1.0-A 低压户储</span></div>
            <div class="task-item_O3qTe"><span data-role="time-label">{{dateText}}</span><span class="subject_cFkCV">61364-1.0-B 低压户储</span></div>
            <div class="task-item_O3qTe"><span data-role="time-label">{{dateText}}</span><span class="subject_cFkCV">61365-1.0-C 低压户储 概要设计</span></div>
            """);

        var scan = await taskPage.FindAndOpenNextDownloadTaskAsync(date, new HashSet<string> { "项目1-YH61363-1.0-A" }, CancellationToken.None);

        Assert.True(scan.HasNewTask);
        Assert.Equal("61364-1.0-B", scan.SelectedVersion);
        Assert.Equal(2, scan.AllMatchedVersions.Count);

        await page.SetContentAsync("""
            <div class="elastic-title-head">（PLM）61364-1.0-B（PCB=21887-1.3）</div>
            <div class="elastic-title-head">61364-1.0（PCB=21887-1.2）</div>
            """);
        var folderText = await taskPage.OpenVersionFolderAsync("61364-1.0-B", CancellationToken.None);
        Assert.Contains("PCB=21887-1.3", folderText, StringComparison.Ordinal);

        await page.SetContentAsync("""
            <div class="elastic-title-head">需求表-YH61364-1.0-B-规格确认书.pdf</div>
            <div class="elastic-title-head">需求表-ZZ61364-1.0-B-规格确认书-回签.pdf</div>
            """);
        Assert.Equal("YH", await taskPage.ExtractCustomerAbbreviationAsync("61364-1.0-B", CancellationToken.None));

        var uploadPage = new TeambitionUploadPage(page, new FileMetadataService(), NullLogger<TeambitionUploadPage>.Instance);
        await page.SetContentAsync("""
            <div class="subject_cFkCV">61364-1.0-B 软件概要设计</div>
            <div class="subject_cFkCV">61364-1.0-B 软件编码与调试</div>
            """);
        Assert.True(await uploadPage.FindAndOpenTaskAsync("61364-1.0-B", overviewDesign: true, CancellationToken.None));
        Assert.True(await uploadPage.FindAndOpenTaskAsync("61364-1.0-B", overviewDesign: false, CancellationToken.None));
    }

    [Fact]
    public async Task DownloadAllAsync_SavesEveryVisibleBrowserDownload()
    {
        var target = Path.Combine(Path.GetTempPath(), "tbtool-download-tests", Guid.NewGuid().ToString("N"));
        try
        {
            await using var runtime = new PlaywrightRuntime();
            var playwright = await runtime.GetAsync(CancellationToken.None);
            await using var browser = await playwright.Chromium.LaunchAsync(new BrowserTypeLaunchOptions { Headless = true });
            var context = await browser.NewContextAsync(new BrowserNewContextOptions { AcceptDownloads = true });
            var page = await context.NewPageAsync();
            var taskPage = new TeambitionTaskPage(page, NullLogger<TeambitionTaskPage>.Instance);
            await page.SetContentAsync("""
                <a class="work-download-handler icon icon-circle-arrow-down-o" download="one.txt" href="data:text/plain,one">下载一</a>
                <a class="work-download-handler icon icon-circle-arrow-down-o" download="two.txt" href="data:text/plain,two">下载二</a>
                """);

            var count = await taskPage.DownloadAllAsync(target, CancellationToken.None);

            Assert.Equal(2, count);
            Assert.Equal("one", await File.ReadAllTextAsync(Path.Combine(target, "one.txt")));
            Assert.Equal("two", await File.ReadAllTextAsync(Path.Combine(target, "two.txt")));
        }
        finally
        {
            if (Directory.Exists(target)) Directory.Delete(target, true);
        }
    }

    [Fact]
    public async Task SoftwareChangePage_FillsAllPythonFieldsWithoutSubmittingFinalCreate()
    {
        await using var runtime = new PlaywrightRuntime();
        var playwright = await runtime.GetAsync(CancellationToken.None);
        await using var browser = await playwright.Chromium.LaunchAsync(new BrowserTypeLaunchOptions { Headless = true });
        var page = await browser.NewPageAsync();
        var html = """
            <li class="nav_bar_detail-tool-create-entry">创建</li>
            <li role="menuitem">任务</li>
            <textarea placeholder="输入标题"></textarea>
            <button>待认领</button>
            <button>设置截止时间</button>
            <div class="date-picker-footer"><button class="next-btn-primary">确定</button></div>
            <div class="object_R0wj__detail">选择项目</div>
            <div role="dialog"><span>选择位置</span><span class="text_value">不放入项目</span><button>确定</button></div>
            <div data-role="item"><span class="title_mjze__detail">类型</span></div>
            <div data-role="item"><span class="title_mjze__detail">迭代</span></div>
            <div class="next-overlay-wrapper opened">
              <input placeholder="搜索" />
              <span>余越</span><span>61363</span><span>变更</span><span>低压户储迭代</span>
            </div>
            <button id="final-create">最终创建</button>
            <script>window.finalCreateClicked=false;document.querySelector('#final-create').onclick=()=>window.finalCreateClicked=true;</script>
            """;
        await page.RouteAsync("https://tbtool.test/**", route => route.FulfillAsync(new RouteFulfillOptions
        {
            Status = 200,
            ContentType = "text/html; charset=utf-8",
            Body = html
        }));
        var steps = new List<int>();
        var changePage = new TeambitionSoftwareChangePage(page);

        await changePage.FillAsync(
            new Uri("https://tbtool.test/home"),
            "61363 软件变更",
            "余越",
            "61363",
            "低压户储迭代",
            (step, _) => steps.Add(step),
            CancellationToken.None);

        Assert.Equal("61363 软件变更", await page.Locator("textarea").InputValueAsync());
        Assert.Equal(Enumerable.Range(1, 12), steps);
        Assert.False(await page.EvaluateAsync<bool>("window.finalCreateClicked"));
    }
}
