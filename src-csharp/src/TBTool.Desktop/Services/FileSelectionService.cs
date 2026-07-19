using System.IO;
using Microsoft.Win32;
namespace TBTool.Desktop.Services;
public interface IFileSelectionService
{
    string? SelectFolder(string title, string? initialDirectory = null);
    IReadOnlyList<string> SelectFiles(string title);
}
public sealed class WpfFileSelectionService : IFileSelectionService
{
    public string? SelectFolder(string title, string? initialDirectory = null)
    {
        var dialog = new OpenFolderDialog { Title = title, InitialDirectory = Directory.Exists(initialDirectory) ? initialDirectory : null, Multiselect = false };
        return dialog.ShowDialog() == true ? dialog.FolderName : null;
    }
    public IReadOnlyList<string> SelectFiles(string title)
    {
        var dialog = new OpenFileDialog { Title = title, Multiselect = true, CheckFileExists = true, Filter = "支持的文件|*.pdf;*.xls;*.xlsx;*.doc;*.docx;*.zip|所有文件|*.*" };
        return dialog.ShowDialog() == true ? dialog.FileNames : [];
    }
}
