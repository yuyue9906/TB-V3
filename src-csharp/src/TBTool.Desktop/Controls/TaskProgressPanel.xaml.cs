using System.Windows; using System.Windows.Controls;
namespace TBTool.Desktop.Controls;
public partial class TaskProgressPanel : UserControl
{
    public static readonly DependencyProperty TitleProperty = DependencyProperty.Register(nameof(Title), typeof(string), typeof(TaskProgressPanel), new PropertyMetadata("任务进度")); public static readonly DependencyProperty StepProperty = DependencyProperty.Register(nameof(Step), typeof(string), typeof(TaskProgressPanel), new PropertyMetadata(string.Empty)); public static readonly DependencyProperty ProgressProperty = DependencyProperty.Register(nameof(Progress), typeof(double), typeof(TaskProgressPanel), new PropertyMetadata(0d));
    public string Title { get => (string)GetValue(TitleProperty); set => SetValue(TitleProperty, value); } public string Step { get => (string)GetValue(StepProperty); set => SetValue(StepProperty, value); } public double Progress { get => (double)GetValue(ProgressProperty); set => SetValue(ProgressProperty, value); } public TaskProgressPanel() => InitializeComponent();
}
