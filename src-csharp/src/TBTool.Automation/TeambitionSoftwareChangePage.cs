using Microsoft.Playwright;

namespace TBTool.Automation;

internal sealed class TeambitionSoftwareChangePage(IPage page)
{
    private static readonly string[] CreateEntrySelectors =
    [
        "li.nav_bar_detail-tool-create-entry", ".nav_bar_detail-tool-create-entry-wrapper",
        "svg:has(use[xlink\\:href='#at-plus-o-fill'])", "svg:has(use[href='#at-plus-o-fill'])", ".next-icon-plus-o-fill"
    ];
    private static readonly string[] TaskMenuSelectors =
    ["li[role='menuitem']:has-text('任务')", ".menu-item:has-text('任务')", "span.menu-item-content__lJ93:has-text('任务')", "i.next-icon-task-board"];
    private static readonly string[] TitleSelectors =
    ["textarea[placeholder*='输入标题']", "textarea.title-text-area__GR9m__detail", ".next-input textarea", "textarea"];
    private static readonly string[] AssigneePickerSelectors =
    ["text=待认领", "button:has-text('待认领')", "[class*='executor']:has-text('待认领')", "[class*='assignee']:has-text('待认领')", "[class*='member']:has-text('待认领')"];
    private static readonly string[] SearchSelectors =
    [".next-overlay-wrapper.opened input[placeholder='搜索']", ".next-overlay-wrapper.opened input[placeholder*='搜索']", "input[placeholder='搜索']", "input[placeholder*='搜索']", ".next-overlay-wrapper.opened input"];
    private static readonly string[] DueDateSelectors =
    ["text=设置截止时间", "button:has-text('设置截止时间')", "span.contchip__content__irje__detail:has-text('设置截止时间')", "[class*='contchip__content']:has-text('设置截止时间')", "[class*='due-date-wrap']:has-text('设置截止时间')", "[class*='task_time']:has-text('设置截止时间')", "i.next-icon-end-date"];
    private static readonly string[] DueDateConfirmSelectors =
    [".date-picker-footer button.next-btn-primary:has-text('确定')", "[class*='date-picker-footer'] button:has-text('确定')", ".dropdown-container__ODgu__detail button:has-text('确定')", "[data-role='popup'] button:has-text('确定')", "button:has-text('确定')"];
    private static readonly string[] ProjectPickerSelectors =
    ["div.object_R0wj__detail:has-text('选择项目')", "[class*='project-wrap']:has-text('选择项目')", "[class*='object_']:has-text('选择项目')", "text=选择项目"];
    private static readonly string[] NoProjectSelectors =
    ["[role='dialog'] [class*='text_']:has-text('不放入项目')", "[role='dialog']:has-text('选择位置') text=不放入项目", ".next-overlay-wrapper.opened [class*='text_']:has-text('不放入项目')", ".next-overlay-wrapper.opened text=不放入项目", "text=不放入项目"];
    private static readonly string[] TypeRowSelectors =
    ["div[data-role='item']:has(.title_mjze__detail:has-text('类型'))", "div[data-role='item']:has-text('类型')", "[class*='item_']:has-text('类型')"];
    private static readonly string[] IterationRowSelectors =
    ["div[data-role='item']:has(.title_mjze__detail:has-text('迭代'))", "div[data-role='item']:has-text('迭代')", "[class*='item_']:has-text('迭代')"];
    private static readonly string[] LocationConfirmSelectors =
    ["[role='dialog']:has-text('选择位置') button:has-text('确定')", ".next-overlay-wrapper.opened button:has-text('确定')", "button.next-btn-primary:has-text('确定')", "button:has-text('确定')"];

    public async Task FillAsync(Uri homeUri, string title, string assignee, string projectNumber, string iteration, Action<int, string>? progress, CancellationToken cancellationToken)
    {
        await page.GotoAsync(homeUri.AbsoluteUri, new PageGotoOptions { WaitUntil = WaitUntilState.DOMContentLoaded, Timeout = 30000 }).WaitAsync(cancellationToken);
        try { await page.WaitForLoadStateAsync(LoadState.NetworkIdle, new PageWaitForLoadStateOptions { Timeout = 15000 }).WaitAsync(cancellationToken); }
        catch (PlaywrightException) { }

        Report(1, "点击左侧创建入口");
        await ClickFirstVisibleAsync(CreateEntrySelectors, cancellationToken);
        await Task.Delay(500, cancellationToken);
        Report(2, "选择创建任务");
        await ClickFirstVisibleAsync(TaskMenuSelectors, cancellationToken);
        await Task.Delay(1000, cancellationToken);
        Report(3, "填写任务标题");
        await FillFirstVisibleAsync(TitleSelectors, title, cancellationToken);

        Report(4, $"选择负责人：{assignee}");
        await ClickFirstVisibleAsync(AssigneePickerSelectors, cancellationToken);
        await FillFirstVisibleAsync(SearchSelectors, assignee, cancellationToken);
        await Task.Delay(800, cancellationToken);
        await ClickOpenedOverlayTextAsync(assignee, cancellationToken);

        Report(5, "确认默认截止时间");
        await ClickFirstVisibleAsync(DueDateSelectors, cancellationToken);
        await ClickFirstVisibleAsync(DueDateConfirmSelectors, cancellationToken);

        Report(6, "打开项目位置选择");
        await ClickFirstVisibleAsync(ProjectPickerSelectors, cancellationToken);
        Report(7, "兼容不放入项目选项");
        await ClickFirstVisibleAsync(NoProjectSelectors, cancellationToken);
        Report(8, $"搜索项目：{projectNumber}");
        await FillFirstVisibleAsync(SearchSelectors, projectNumber, cancellationToken);
        await Task.Delay(1000, cancellationToken);
        await ClickOpenedOverlayTextAsync(projectNumber, cancellationToken);

        Report(9, "检查任务类型为变更");
        await SelectRowValueAsync(TypeRowSelectors, "变更", cancellationToken);
        Report(10, $"选择迭代：{iteration}");
        await SelectRowValueAsync(IterationRowSelectors, iteration, cancellationToken);
        Report(11, "确认项目位置");
        await ClickFirstVisibleAsync(LocationConfirmSelectors, cancellationToken);
        Report(12, "表单填写完成，等待人工确认创建");

        void Report(int step, string message) => progress?.Invoke(step, message);
    }

    private async Task SelectRowValueAsync(IEnumerable<string> rowSelectors, string value, CancellationToken cancellationToken)
    {
        var row = await FindFirstVisibleAsync(rowSelectors, 10000, cancellationToken);
        var current = string.Empty;
        try { current = await row.InnerTextAsync(new LocatorInnerTextOptions { Timeout = 3000 }).WaitAsync(cancellationToken); }
        catch (PlaywrightException) { }
        if (current.Contains(value, StringComparison.Ordinal))
            return;
        await row.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);
        await Task.Delay(800, cancellationToken);
        await ClickOpenedOverlayTextAsync(value, cancellationToken);
    }

    private async Task ClickOpenedOverlayTextAsync(string text, CancellationToken cancellationToken)
    {
        var overlay = page.Locator(".next-overlay-wrapper.opened");
        var target = overlay.GetByText(text).First;
        if (await target.CountAsync().WaitAsync(cancellationToken) == 0)
            target = page.GetByText(text).First;
        await target.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = 10000 }).WaitAsync(cancellationToken);
        await target.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);
    }

    private async Task ClickFirstVisibleAsync(IEnumerable<string> selectors, CancellationToken cancellationToken)
    {
        var target = await FindFirstVisibleAsync(selectors, 5000, cancellationToken);
        await target.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);
    }

    private async Task FillFirstVisibleAsync(IEnumerable<string> selectors, string value, CancellationToken cancellationToken)
    {
        var target = await FindFirstVisibleAsync(selectors, 10000, cancellationToken);
        await target.ClickAsync(new LocatorClickOptions { Force = true }).WaitAsync(cancellationToken);
        await target.FillAsync(value).WaitAsync(cancellationToken);
    }

    private async Task<ILocator> FindFirstVisibleAsync(IEnumerable<string> selectors, float timeout, CancellationToken cancellationToken)
    {
        PlaywrightException? lastError = null;
        foreach (var selector in selectors)
        {
            try
            {
                var locator = page.Locator(selector).First;
                await locator.WaitForAsync(new LocatorWaitForOptions { State = WaitForSelectorState.Visible, Timeout = timeout }).WaitAsync(cancellationToken);
                return locator;
            }
            catch (PlaywrightException ex) { lastError = ex; }
        }
        throw new InvalidOperationException($"未找到可见控件。已尝试：{string.Join(", ", selectors)}", lastError);
    }
}
