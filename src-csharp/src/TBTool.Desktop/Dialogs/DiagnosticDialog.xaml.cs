using System.Windows;
namespace TBTool.Desktop.Dialogs;
public partial class DiagnosticDialog : Window
{
    public string DiagnosticText { get; }
    public DiagnosticDialog() : this(BuildSafeSummary()) { }
    public DiagnosticDialog(string diagnosticText) { DiagnosticText = diagnosticText; InitializeComponent(); DataContext = this; }
    private static string BuildSafeSummary() => $"应用版本: 0.4.0-preview{Environment.NewLine}.NET: {Environment.Version}{Environment.NewLine}操作系统: {Environment.OSVersion}{Environment.NewLine}64 位进程: {Environment.Is64BitProcess}{Environment.NewLine}计算机名、用户名和本地完整路径: 已隐藏";
}
