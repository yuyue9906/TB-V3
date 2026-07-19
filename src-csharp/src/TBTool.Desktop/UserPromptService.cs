using System.IO;
using System.Windows;
using Microsoft.Win32;
namespace TBTool.Desktop;
public interface IUserPromptService { bool ConfirmLogout(); void ShowError(string message); void CopyText(string text); bool ExportText(string suggestedFileName, string text); }
public sealed class WpfUserPromptService : IUserPromptService
{
    public bool ConfirmLogout() => MessageBox.Show("确定要退出当前账号并清除登录状态吗？", "确认注销", MessageBoxButton.YesNo, MessageBoxImage.Question) == MessageBoxResult.Yes;
    public void ShowError(string message) => MessageBox.Show(message, "TBTool", MessageBoxButton.OK, MessageBoxImage.Warning);
    public void CopyText(string text) { if (!string.IsNullOrEmpty(text)) Clipboard.SetText(text); }
    public bool ExportText(string suggestedFileName, string text) { var dialog = new SaveFileDialog { Title = "导出运行日志", FileName = suggestedFileName, DefaultExt = ".log", Filter = "日志文件|*.log|文本文件|*.txt" }; if (dialog.ShowDialog() != true) return false; File.WriteAllText(dialog.FileName, text); return true; }
}
