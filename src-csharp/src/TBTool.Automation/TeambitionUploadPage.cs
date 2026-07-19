using Microsoft.Extensions.Logging;
using Microsoft.Playwright;
using TBTool.Application;

namespace TBTool.Automation;

internal sealed class TeambitionUploadPage(IPage page, IFileMetadataService metadataService, ILogger<TeambitionUploadPage> logger)
{
    public async Task NavigateAsync(Uri taskUri, CancellationToken cancellationToken)
    {
        await page.GotoAsync(taskUri.AbsoluteUri, new PageGotoOptions { WaitUntil = WaitUntilState.DOMContentLoaded, Timeout = 30000 }).WaitAsync(cancellationToken);
        await page.Locator(TeambitionSelectors.Subject).First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 15000 }).WaitAsync(cancellationToken);
    }

    public async Task<bool> FindAndOpenTaskAsync(string projectVersion, bool overviewDesign, CancellationToken cancellationToken)
    {
        var subjects = page.Locator(TeambitionSelectors.Subject);
        var count = await subjects.CountAsync().WaitAsync(cancellationToken);
        for (var index = 0; index < count; index++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var subject = subjects.Nth(index);
            var title = (await subject.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
            var matches = title.Contains(projectVersion, StringComparison.OrdinalIgnoreCase)
                && (overviewDesign ? title.Contains("概要设计", StringComparison.Ordinal) : !title.Contains("概要设计", StringComparison.Ordinal));
            if (!matches)
                continue;
            await subject.ScrollIntoViewIfNeededAsync().WaitAsync(cancellationToken);
            await subject.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);
            await Task.Delay(2000, cancellationToken);
            return true;
        }
        return false;
    }

    public async Task UploadAndFillAsync(
        IReadOnlyList<string> filePaths,
        string projectVersion,
        string targetFolderName,
        decimal actualHours,
        Action<int, string>? step,
        CancellationToken cancellationToken)
    {
        Report(1, "打开文件提交区域");
        var instructions = page.GetByText("文件上传后状态请从“进行中”切换为“评审中”").First;
        await instructions.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 10000 }).WaitAsync(cancellationToken);
        await instructions.ClickAsync().WaitAsync(cancellationToken);

        Report(2, "打开文件库选择器");
        var libraryButtons = page.GetByText("从文件库选择");
        var libraryCount = await libraryButtons.CountAsync().WaitAsync(cancellationToken);
        if (libraryCount == 0)
            throw new InvalidOperationException("未找到“从文件库选择”按钮。");
        var libraryButton = libraryButtons.Nth(libraryCount > 1 ? 1 : 0);
        await libraryButton.ScrollIntoViewIfNeededAsync().WaitAsync(cancellationToken);
        await libraryButton.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);

        Report(3, "选择项目版本目录");
        var fileNames = page.Locator(".file-name__vGWn__detail");
        await fileNames.First.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 10000 }).WaitAsync(cancellationToken);
        ILocator? versionFolder = null;
        var fileNameCount = await fileNames.CountAsync().WaitAsync(cancellationToken);
        for (var index = 0; index < fileNameCount; index++)
        {
            var candidate = fileNames.Nth(index);
            var text = (await candidate.InnerTextAsync().WaitAsync(cancellationToken)).Trim();
            if (TeambitionBusinessRules.IsExactVersionFolder(text, projectVersion))
            {
                versionFolder = candidate;
                break;
            }
        }
        if (versionFolder is null)
            throw new InvalidOperationException($"未找到匹配的文件库目录：{projectVersion}");
        await versionFolder.ClickAsync().WaitAsync(cancellationToken);

        Report(4, $"进入{targetFolderName}");
        var containers = page.Locator("div[class*='folder-container']");
        ILocator targetFolder;
        if (await containers.CountAsync().WaitAsync(cancellationToken) >= 2)
        {
            targetFolder = containers.Nth(1).GetByText(targetFolderName, new LocatorGetByTextOptions { Exact = true });
            if (await targetFolder.CountAsync().WaitAsync(cancellationToken) == 0)
                targetFolder = page.GetByText(targetFolderName, new PageGetByTextOptions { Exact = true }).First;
        }
        else
        {
            targetFolder = page.GetByText(targetFolderName, new PageGetByTextOptions { Exact = true }).First;
        }
        await targetFolder.ScrollIntoViewIfNeededAsync().WaitAsync(cancellationToken);
        await targetFolder.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);

        Report(5, "打开上传菜单");
        await page.Locator("button[name='plus-o-fill']").First.ClickAsync().WaitAsync(cancellationToken);
        Report(6, "选择待上传文件");
        var chooserTask = page.WaitForFileChooserAsync(new PageWaitForFileChooserOptions { Timeout = 10000 });
        await page.GetByText("上传文件").First.ClickAsync().WaitAsync(cancellationToken);
        var chooser = await chooserTask.WaitAsync(cancellationToken);
        await chooser.SetFilesAsync(filePaths).WaitAsync(cancellationToken);

        Report(7, "等待上传并确认");
        var confirm = page.Locator("div[role='dialog'] button").Filter(new LocatorFilterOptions { HasText = $"({filePaths.Count})" }).First;
        try
        {
            await confirm.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 60000 }).WaitAsync(cancellationToken);
        }
        catch (PlaywrightException)
        {
            confirm = page.GetByText($"确定({filePaths.Count})").First;
            await confirm.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 5000 }).WaitAsync(cancellationToken);
        }
        await confirm.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);
        await Task.Delay(3000, cancellationToken);

        Report(8, "填写文件哈希信息");
        var description = await metadataService.BuildUploadDescriptionAsync(filePaths, cancellationToken);
        var hashArea = page.Locator(".rtf-field-wrapper__J7Kg__detail.previewable:has-text('待添加')").First;
        if (await hashArea.CountAsync().WaitAsync(cancellationToken) == 0)
        {
            var row = page.Locator("div:has(div:text('PLM编号'))").First;
            hashArea = row.Locator("div").Nth(1);
        }
        await hashArea.ClickAsync().WaitAsync(cancellationToken);
        await page.Keyboard.InsertTextAsync(description).WaitAsync(cancellationToken);
        await page.Keyboard.PressAsync("Enter").WaitAsync(cancellationToken);

        Report(9, "保留原审核人");
        Report(10, "保存文件信息");
        var save = page.Locator("xpath=//*[@id='detail-scrollable']/div/div[4]/div[1]/div[13]/div[2]/div/div/div/div[2]/button[2]");
        if (await save.CountAsync().WaitAsync(cancellationToken) == 0)
            save = page.GetByRole(AriaRole.Button, new PageGetByRoleOptions { Name = "保存" }).First;
        if (await save.CountAsync().WaitAsync(cancellationToken) > 0)
            await save.ClickAsync(new LocatorClickOptions { Force = true, Timeout = 3000 }).WaitAsync(cancellationToken);
        await Task.Delay(2000, cancellationToken);

        Report(11, "填写实际工时");
        await FillWorkHoursBestEffortAsync(targetFolderName == "软件需求分析（概要设计）" ? 0.2m : actualHours, cancellationToken);
        Report(12, "自动填写完成，等待人工校验");

        void Report(int number, string message) => step?.Invoke(number, message);
    }

    private async Task FillWorkHoursBestEffortAsync(decimal hours, CancellationToken cancellationToken)
    {
        try
        {
            var workHours = page.Locator("xpath=//*[@id='detail-scrollable']/div/div[5]/div/div[1]/div[2]/div");
            await workHours.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 5000 }).WaitAsync(cancellationToken);
            await workHours.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);
            var status = page.Locator("xpath=//*[@id='detail-scrollable']/div/div[5]/div/div[2]/div[2]/div[1]/div[3]/div[2]/div/div/div/div/span").First;
            try { await status.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 3000 }).WaitAsync(cancellationToken); }
            catch (PlaywrightException) { return; }
            if (!(await status.InnerTextAsync().WaitAsync(cancellationToken)).Contains("待添加", StringComparison.Ordinal))
                return;
            await status.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);

            var frame = page.FrameLocator("iframe[src*='work-time-client/add/actual']");
            var input = frame.Locator("xpath=/html/body/div[3]/div/div/div/div[1]/div[2]/div/form/div[1]/div[3]/div[2]/input");
            await input.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 10000 }).WaitAsync(cancellationToken);
            await input.FillAsync(hours.ToString("0.0", System.Globalization.CultureInfo.InvariantCulture)).WaitAsync(cancellationToken);
            await frame.Locator("xpath=/html/body/div[3]/div/div/div/div[1]/div[2]/div/form/div[1]/div[5]/textarea").FillAsync("已完成").WaitAsync(cancellationToken);
            await frame.Locator("xpath=/html/body/div[3]/div/div/div/div[1]/div[2]/div/form/div[2]/button/span").ClickAsync().WaitAsync(cancellationToken);
        }
        catch (PlaywrightException ex)
        {
            logger.LogWarning(ex, "Work-hours entry was unavailable or already completed.");
        }
    }
}
