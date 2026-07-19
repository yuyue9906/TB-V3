using Microsoft.Extensions.Logging;
using Microsoft.Playwright;
using TBTool.Application;

namespace TBTool.Automation;

internal sealed record DownloadTaskScan(bool HasNewTask, string? SelectedVersion, IReadOnlyDictionary<string, string> AllMatchedVersions);

internal sealed class TeambitionTaskPage(IPage page, ILogger<TeambitionTaskPage> logger)
{
    public async Task NavigateAsync(Uri uri, CancellationToken cancellationToken)
    {
        await page.GotoAsync(uri.AbsoluteUri, new PageGotoOptions { WaitUntil = WaitUntilState.DOMContentLoaded, Timeout = 30000 }).WaitAsync(cancellationToken);
        try { await page.WaitForLoadStateAsync(LoadState.NetworkIdle, new PageWaitForLoadStateOptions { Timeout = 10000 }).WaitAsync(cancellationToken); }
        catch (PlaywrightException) { }
        await DismissNotificationAsync(cancellationToken);
    }

    public async Task<DownloadTaskScan> FindAndOpenNextDownloadTaskAsync(DateOnly targetDate, IReadOnlySet<string> existingNames, CancellationToken cancellationToken)
    {
        await DismissNotificationAsync(cancellationToken);
        await page.Locator(TeambitionSelectors.TaskItem).First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Attached, Timeout = 20000 }).WaitAsync(cancellationToken);
        var items = page.Locator(TeambitionSelectors.TaskItem);
        var count = await items.CountAsync().WaitAsync(cancellationToken);
        var allMatched = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        ILocator? selected = null;
        string? selectedVersion = null;

        for (var index = 0; index < count; index++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var item = items.Nth(index);
            var subjectLocator = item.Locator(TeambitionSelectors.Subject).First;
            var timeLocator = item.Locator(TeambitionSelectors.TimeLabel).First;
            if (await subjectLocator.CountAsync().WaitAsync(cancellationToken) == 0 || await timeLocator.CountAsync().WaitAsync(cancellationToken) == 0)
                continue;
            var itemText = (await item.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
            var subject = (await subjectLocator.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
            var time = (await timeLocator.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
            if (!TeambitionBusinessRules.IsDownloadTaskCandidate(new(subject, time, itemText), targetDate, DateOnly.FromDateTime(DateTime.Today)))
                continue;
            var version = TeambitionBusinessRules.ExtractTaskVersion(subject);
            allMatched[version] = time;
            if (selected is null && !TeambitionBusinessRules.IsAlreadyDownloaded(version, existingNames))
            {
                selected = item;
                selectedVersion = version;
            }
        }

        if (selected is null)
            return new(false, null, allMatched);

        await DismissNotificationAsync(cancellationToken);
        await selected.ClickAsync().WaitAsync(cancellationToken);
        await Task.Delay(TimeSpan.FromSeconds(3), cancellationToken);
        try { await page.WaitForLoadStateAsync(LoadState.NetworkIdle, new PageWaitForLoadStateOptions { Timeout = 10000 }).WaitAsync(cancellationToken); }
        catch (PlaywrightException) { }
        return new(true, selectedVersion, allMatched);
    }

    public async Task EnsureInProgressBestEffortAsync(CancellationToken cancellationToken)
    {
        try
        {
            var status = page.Locator(TeambitionSelectors.TaskStatus).First;
            await status.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 10000 }).WaitAsync(cancellationToken);
            var text = (await status.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
            if (text.Contains("进行中", StringComparison.Ordinal) || !text.Contains("待启动", StringComparison.Ordinal))
                return;
            await status.ClickAsync().WaitAsync(cancellationToken);
            var menu = page.Locator(TeambitionSelectors.InProgressMenuItem).First;
            await menu.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 5000 }).WaitAsync(cancellationToken);
            await menu.ClickAsync().WaitAsync(cancellationToken);
            for (var attempt = 0; attempt < 10; attempt++)
            {
                await Task.Delay(500, cancellationToken);
                if ((await status.InnerTextAsync().WaitAsync(cancellationToken)).Contains("进行中", StringComparison.Ordinal))
                    return;
            }
            logger.LogWarning("Task status did not visibly change to in-progress.");
        }
        catch (PlaywrightException ex)
        {
            logger.LogWarning(ex, "Task status switch failed; preserving Python best-effort behavior.");
        }
    }

    public async Task NavigateToProjectFilesAsync(CancellationToken cancellationToken)
    {
        var before = page.Url;
        await page.Locator(TeambitionSelectors.ProjectLink).First.ClickAsync().WaitAsync(cancellationToken);
        try { await page.WaitForURLAsync(url => !string.Equals(url, before, StringComparison.Ordinal), new PageWaitForURLOptions { Timeout = 15000 }).WaitAsync(cancellationToken); }
        catch (PlaywrightException) { }
        var fileTab = page.Locator(TeambitionSelectors.ProjectFileTab).First;
        await fileTab.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 15000 }).WaitAsync(cancellationToken);
        await fileTab.ClickAsync().WaitAsync(cancellationToken);
        await page.Locator(TeambitionSelectors.ElasticTitle).First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Attached, Timeout = 15000 }).WaitAsync(cancellationToken);
    }

    public async Task<string> OpenVersionFolderAsync(string projectVersion, CancellationToken cancellationToken)
    {
        var titles = page.Locator(TeambitionSelectors.ElasticTitle);
        await titles.First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Attached, Timeout = 20000 }).WaitAsync(cancellationToken);
        var count = await titles.CountAsync().WaitAsync(cancellationToken);
        for (var index = 0; index < count; index++)
        {
            var title = titles.Nth(index);
            var text = (await title.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
            if (!TeambitionBusinessRules.IsExactVersionFolder(text, projectVersion))
                continue;
            await title.ClickAsync().WaitAsync(cancellationToken);
            try { await page.WaitForLoadStateAsync(LoadState.NetworkIdle, new PageWaitForLoadStateOptions { Timeout = 10000 }).WaitAsync(cancellationToken); }
            catch (PlaywrightException) { }
            return text;
        }
        throw new InvalidOperationException($"未找到与版本号“{projectVersion}”精确匹配的文件库目录。");
    }

    public async Task OpenDemandMaterialsAsync(CancellationToken cancellationToken)
    {
        var oldFirst = page.Locator(TeambitionSelectors.ElasticTitle).First;
        await page.Locator(TeambitionSelectors.DemandMaterials).First.ClickAsync().WaitAsync(cancellationToken);
        try { await oldFirst.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Detached, Timeout = 10000 }).WaitAsync(cancellationToken); }
        catch (PlaywrightException) { }
        await page.Locator(TeambitionSelectors.ElasticTitle).First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Attached, Timeout = 20000 }).WaitAsync(cancellationToken);
    }

    public async Task<string?> ExtractCustomerAbbreviationAsync(string projectVersion, CancellationToken cancellationToken)
    {
        var titles = page.Locator(TeambitionSelectors.ElasticTitle);
        for (var attempt = 0; attempt < 5; attempt++)
        {
            try { await titles.First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Attached, Timeout = 10000 }).WaitAsync(cancellationToken); }
            catch (PlaywrightException) when (attempt < 4) { await Task.Delay(2000, cancellationToken); continue; }
            var count = await titles.CountAsync().WaitAsync(cancellationToken);
            if (count == 0 && attempt < 4) { await Task.Delay(2000, cancellationToken); continue; }
            for (var index = 0; index < count; index++)
            {
                var fileName = (await titles.Nth(index).InnerTextAsync().WaitAsync(cancellationToken)).Trim();
                var customer = TeambitionBusinessRules.ExtractCustomerAbbreviation(fileName, projectVersion);
                if (!string.IsNullOrWhiteSpace(customer))
                    return customer;
            }
            return null;
        }
        return null;
    }

    public async Task<int> DownloadAllAsync(string targetDirectory, CancellationToken cancellationToken)
    {
        Directory.CreateDirectory(targetDirectory);
        var buttons = page.Locator(TeambitionSelectors.DownloadButton);
        var count = await buttons.CountAsync().WaitAsync(cancellationToken);
        var downloaded = 0;
        for (var index = 0; index < count; index++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var button = buttons.Nth(index);
            if (!await button.IsVisibleAsync().WaitAsync(cancellationToken))
                continue;
            var downloadTask = page.WaitForDownloadAsync(new PageWaitForDownloadOptions { Timeout = 120000 });
            await button.ClickAsync().WaitAsync(cancellationToken);
            var download = await downloadTask.WaitAsync(cancellationToken);
            var safeName = Path.GetFileName(download.SuggestedFilename);
            if (string.IsNullOrWhiteSpace(safeName))
                safeName = $"download-{downloaded + 1}";
            await download.SaveAsAsync(Path.Combine(targetDirectory, safeName)).WaitAsync(cancellationToken);
            downloaded++;
            await Task.Delay(500, cancellationToken);
        }
        return downloaded;
    }

    public async Task SwitchSiblingStatusBestEffortAsync(string projectVersion, CancellationToken cancellationToken)
    {
        try
        {
            var items = page.Locator(TeambitionSelectors.MiddleContainer);
            await items.First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Attached, Timeout = 20000 }).WaitAsync(cancellationToken);
            var count = await items.CountAsync().WaitAsync(cancellationToken);
            for (var index = 0; index < count; index++)
            {
                var item = items.Nth(index);
                var text = (await item.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
                if (!string.Equals(TeambitionBusinessRules.ExtractTaskVersion(text), projectVersion, StringComparison.OrdinalIgnoreCase))
                    continue;
                if (!text.Contains("待启动", StringComparison.Ordinal))
                    return;
                await item.ClickAsync().WaitAsync(cancellationToken);
                await EnsureInProgressBestEffortAsync(cancellationToken);
                return;
            }
            logger.LogWarning("No exact sibling task found for {ProjectVersion}.", projectVersion);
        }
        catch (Exception ex) when (ex is PlaywrightException or System.TimeoutException)
        {
            logger.LogWarning(ex, "Sibling task lookup was unavailable for {ProjectVersion}; download result is preserved.", projectVersion);
        }
    }

    private async Task DismissNotificationAsync(CancellationToken cancellationToken)
    {
        try
        {
            var modal = page.Locator(TeambitionSelectors.NotificationModal).First;
            if (await modal.CountAsync().WaitAsync(cancellationToken) == 0 || !await modal.IsVisibleAsync().WaitAsync(cancellationToken))
                return;
            var cancel = page.Locator(TeambitionSelectors.NotificationCancel).First;
            if (await cancel.CountAsync().WaitAsync(cancellationToken) > 0)
                await cancel.ClickAsync().WaitAsync(cancellationToken);
        }
        catch (PlaywrightException) { }
    }
}
