using System.Collections.Specialized;
using System.Windows;
using System.Windows.Controls;
namespace TBTool.Desktop.Controls;
public partial class LogPanel : UserControl
{
    private INotifyCollectionChanged? _observed;
    public LogPanel() => InitializeComponent();
    private void OnLoaded(object sender, RoutedEventArgs e) { if (_observed is not null) _observed.CollectionChanged -= OnCollectionChanged; _observed = LogList.ItemsSource as INotifyCollectionChanged; if (_observed is not null) _observed.CollectionChanged += OnCollectionChanged; ScrollToEnd(); }
    private void OnCollectionChanged(object? sender, NotifyCollectionChangedEventArgs e) { if (DataContext is MainWindowViewModel vm && !vm.IsLogAutoScrollPaused) Dispatcher.BeginInvoke(ScrollToEnd); }
    private void OnExpanded(object sender, RoutedEventArgs e) => ScrollToEnd();
    private void ScrollToEnd() { if (LogList is not null && LogList.Items.Count > 0) LogList.ScrollIntoView(LogList.Items[^1]); }
}
