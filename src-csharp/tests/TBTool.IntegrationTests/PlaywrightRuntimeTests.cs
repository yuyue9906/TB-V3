using Microsoft.Playwright;
using TBTool.Automation;
using Xunit;

namespace TBTool.IntegrationTests;

public sealed class PlaywrightRuntimeTests
{
    [Fact]
    public async Task Chromium_can_launch_render_page_and_close()
    {
        await using var runtime = new PlaywrightRuntime();
        var playwright = await runtime.GetAsync(CancellationToken.None);
        await using var browser = await playwright.Chromium.LaunchAsync(new BrowserTypeLaunchOptions { Headless = true });
        var page = await browser.NewPageAsync();

        await page.SetContentAsync("<html><head><title>TBTool Browser Smoke Test</title></head><body>ok</body></html>");

        Assert.Equal("TBTool Browser Smoke Test", await page.TitleAsync());
    }
}
