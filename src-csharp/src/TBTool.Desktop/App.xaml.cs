using System.Windows;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using TBTool.Application;
using TBTool.Automation;
using TBTool.Desktop.Services;
using TBTool.Desktop.ViewModels;
using TBTool.Infrastructure;

namespace TBTool.Desktop;

public partial class App : System.Windows.Application
{
    private IHost? _host;
    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        DispatcherUnhandledException += (_, args) => { MessageBox.Show("程序发生未处理错误，请查看本地日志。", "TBTool", MessageBoxButton.OK, MessageBoxImage.Error); args.Handled = true; };
        AppDomain.CurrentDomain.UnhandledException += (_, args) => Console.Error.WriteLine(args.ExceptionObject);
        try
        {
            var paths = AppPaths.Create();
            _host = Host.CreateDefaultBuilder(e.Args).ConfigureLogging(logging => logging.AddSimpleConsole()).ConfigureServices(services =>
            {
                services.AddTbToolInfrastructure(paths);
                services.AddTbToolAutomation(new TeambitionLoginOptions { DiagnosticDirectory = paths.DiagnosticDirectory });
                services.AddSingleton<IUserPromptService, WpfUserPromptService>();
                services.AddSingleton<IFileSelectionService, WpfFileSelectionService>();
                services.AddSingleton<DownloadViewModel>(); services.AddSingleton<UploadViewModel>(); services.AddSingleton<SoftwareChangeViewModel>();
                services.AddSingleton<MainWindowViewModel>(); services.AddSingleton<MainWindow>();
            }).Build();
            await _host.StartAsync();
            await _host.Services.GetRequiredService<ITaskExecutionRepository>().InitializeAsync(CancellationToken.None);
            var window = _host.Services.GetRequiredService<MainWindow>(); MainWindow = window; window.Show();
        }
        catch (Exception ex) { Console.Error.WriteLine(ex); MessageBox.Show($"程序初始化失败：{ex.Message}", "TBTool", MessageBoxButton.OK, MessageBoxImage.Error); Shutdown(-1); }
    }
    protected override async void OnExit(ExitEventArgs e) { if (_host is not null) { await _host.StopAsync(TimeSpan.FromSeconds(5)); _host.Dispose(); } base.OnExit(e); }
}
