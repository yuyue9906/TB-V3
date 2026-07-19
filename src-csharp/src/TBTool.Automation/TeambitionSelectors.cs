namespace TBTool.Automation;

internal static class TeambitionSelectors
{
    public const string TaskItem = ".task-item_O3qTe";
    public const string TimeLabel = "[data-role='time-label']";
    public const string Subject = ".subject_cFkCV";
    public const string ProjectLink = ".url-handler:has-text('前往项目：')";
    public const string ProjectFileTab = ".hinted.hint-content.name:has-text('文件')";
    public const string ElasticTitle = ".elastic-title-head";
    public const string ListItem = ".list-item-display";
    public const string DemandMaterials = ".list-item-display:has-text('需求资料')";
    public const string DownloadButton = ".work-download-handler.icon.icon-circle-arrow-down-o";
    public const string MiddleContainer = ".middle_D10Q0";
    public const string TaskStatus = ".status-checkbox-taskflow__GOk0__detail, .status-tag-1__M0af__detail";
    public const string InProgressMenuItem = ".next-menu-item:has-text('进行中')";
    public const string NotificationModal = ".notification-modal";
    public const string NotificationCancel = ".notification-modal button:has-text('取消')";
}
