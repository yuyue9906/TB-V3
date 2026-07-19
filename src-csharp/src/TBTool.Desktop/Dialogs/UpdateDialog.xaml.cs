using System.Windows;
namespace TBTool.Desktop.Dialogs;
public partial class UpdateDialog : Window
{
    public string Version { get; init; } = "待获取"; public string PublishedAt { get; init; } = "待获取"; public string ReleaseNotes { get; init; } = "暂无更新说明"; public double Progress { get; init; } public string DownloadStatus { get; init; } = "等待下载"; public string DownloadMetrics { get; init; } = "0 MB / 0 MB · 0 KB/s";
    public UpdateDialog() { InitializeComponent(); DataContext = this; }
}
