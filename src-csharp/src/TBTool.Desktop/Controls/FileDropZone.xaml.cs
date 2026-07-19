using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using TBTool.Desktop.ViewModels;
namespace TBTool.Desktop.Controls;
public partial class FileDropZone : UserControl
{
    public FileDropZone() => InitializeComponent();
    private void OnClick(object sender, MouseButtonEventArgs e) { if (DataContext is UploadViewModel vm && vm.AddFilesCommand.CanExecute(null)) vm.AddFilesCommand.Execute(null); }
    private void OnDrop(object sender, DragEventArgs e) { Outline.Fill = new SolidColorBrush(Color.FromRgb(248, 250, 255)); if (DataContext is UploadViewModel vm && e.Data.GetData(DataFormats.FileDrop) is string[] paths) vm.AddPaths(paths); }
    private void OnDragEnter(object sender, DragEventArgs e) { e.Effects = e.Data.GetDataPresent(DataFormats.FileDrop) ? DragDropEffects.Copy : DragDropEffects.None; Outline.Fill = new SolidColorBrush(Color.FromRgb(234, 241, 255)); e.Handled = true; }
    private void OnDragLeave(object sender, DragEventArgs e) => Outline.Fill = new SolidColorBrush(Color.FromRgb(248, 250, 255));
}
