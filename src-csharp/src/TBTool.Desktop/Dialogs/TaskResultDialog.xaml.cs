using System.Collections.ObjectModel;
using System.Windows;
namespace TBTool.Desktop.Dialogs;
public sealed record TaskResultItem(string Name, string Status, string Detail = "");
public partial class TaskResultDialog : Window
{
    public ObservableCollection<TaskResultItem> Items { get; } = [];
    public string SummaryText => $"本次共计匹配到 {Items.Count} 个项目"; public string SuccessText => $"成功：{Items.Count(x => x.Status == "成功")}"; public string SkippedText => $"跳过：{Items.Count(x => x.Status == "跳过")}"; public string FailedText => $"失败：{Items.Count(x => x.Status == "失败")}";
    public TaskResultDialog() { InitializeComponent(); DataContext = this; }
    public TaskResultDialog(IEnumerable<TaskResultItem> items) : this() { foreach (var item in items) Items.Add(item); }
}
