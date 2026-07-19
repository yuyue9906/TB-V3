using System.Collections.ObjectModel;
using System.Windows.Input;
using Microsoft.Extensions.Logging;
using TBTool.Application;
using TBTool.Desktop.ViewModels;
using UiLogLevel = TBTool.Desktop.ViewModels.LogLevel;
namespace TBTool.Desktop;
public sealed class MainWindowViewModel : ViewModelBase
{
    private readonly ILoginUseCase _login; private readonly IUserPromptService _prompts; private readonly ILogger<MainWindowViewModel> _logger; private CancellationTokenSource? _cancellation;
    private object _currentPage; private bool _isBusy; private bool _isLoggedIn; private bool _isLogAutoScrollPaused; private string _loginButtonText = "未登录（点击登录）"; private string _statusText = "就绪"; private int _successCount; private int _failedCount;
    public MainWindowViewModel(ILoginUseCase login, IUserPromptService prompts, ILogger<MainWindowViewModel> logger, DownloadViewModel download, UploadViewModel upload, SoftwareChangeViewModel softwareChange)
    {
        _login = login; _prompts = prompts; _logger = logger; Download = download; Upload = upload; SoftwareChange = softwareChange; _currentPage = Download;
        ShowDownloadCommand = new RelayCommand(() => CurrentPage = Download); ShowUploadCommand = new RelayCommand(() => CurrentPage = Upload); ShowSoftwareChangeCommand = new RelayCommand(() => CurrentPage = SoftwareChange);
        ToggleLoginCommand = new AsyncCommand(ToggleLoginAsync, () => !IsBusy); CancelCommand = new RelayCommand(CancelCurrentOperation, () => IsBusy);
        ClearLogsCommand = new RelayCommand(ClearLogs, () => Logs.Count > 0); CopyLogsCommand = new RelayCommand(CopyLogs, () => Logs.Count > 0); ExportLogsCommand = new RelayCommand(ExportLogs, () => Logs.Count > 0);
        Download.Activity += HandleBusinessActivity; Upload.Activity += HandleBusinessActivity; SoftwareChange.Activity += HandleBusinessActivity;
        AddLog(UiLogLevel.Information, "桌面界面已启动，等待用户操作。");
    }
    public DownloadViewModel Download { get; } public UploadViewModel Upload { get; } public SoftwareChangeViewModel SoftwareChange { get; }
    public ObservableCollection<LogEntryViewModel> Logs { get; } = [];
    public ICommand ShowDownloadCommand { get; } public ICommand ShowUploadCommand { get; } public ICommand ShowSoftwareChangeCommand { get; } public ICommand ToggleLoginCommand { get; } public ICommand CancelCommand { get; }
    public ICommand ClearLogsCommand { get; } public ICommand CopyLogsCommand { get; } public ICommand ExportLogsCommand { get; }
    public string VersionText => "版本 0.4.0-preview"; public string NetworkText => "网络：待检测"; public string TaskCountText => $"成功 {_successCount} / 失败 {_failedCount}";
    public object CurrentPage { get => _currentPage; private set { if (SetProperty(ref _currentPage, value)) { OnPropertyChanged(nameof(IsDownloadSelected)); OnPropertyChanged(nameof(IsUploadSelected)); OnPropertyChanged(nameof(IsSoftwareChangeSelected)); } } }
    public bool IsDownloadSelected => ReferenceEquals(CurrentPage, Download); public bool IsUploadSelected => ReferenceEquals(CurrentPage, Upload); public bool IsSoftwareChangeSelected => ReferenceEquals(CurrentPage, SoftwareChange);
    public bool IsBusy { get => _isBusy; private set { if (SetProperty(ref _isBusy, value)) RaiseCommandStates(); } } public bool IsLoggedIn { get => _isLoggedIn; private set => SetProperty(ref _isLoggedIn, value); }
    public bool IsLogAutoScrollPaused { get => _isLogAutoScrollPaused; set => SetProperty(ref _isLogAutoScrollPaused, value); }
    public string LoginButtonText { get => _loginButtonText; private set => SetProperty(ref _loginButtonText, value); } public string StatusText { get => _statusText; private set => SetProperty(ref _statusText, value); } public string LoginStatusText => IsLoggedIn ? "已登录" : "未登录";
    public async Task InitializeAsync() { try { var current = await _login.GetCurrentAsync(CancellationToken.None); ApplyLoginState(current?.UserName); } catch (Exception ex) { _logger.LogWarning(ex, "Stored login state could not be loaded."); ApplyLoginState(null); StatusText = "本地登录状态无效，请重新登录"; } }
    public void CancelCurrentOperation() { _cancellation?.Cancel(); Download.Cancel(); Upload.Cancel(); SoftwareChange.Cancel(); }
    private async Task ToggleLoginAsync()
    {
        if (IsLoggedIn) { if (!_prompts.ConfirmLogout()) return; await _login.LogoutAsync(CancellationToken.None); ApplyLoginState(null); StatusText = "已注销账号"; AddLog(UiLogLevel.Information, "已注销当前账号。"); return; }
        IsBusy = true; _cancellation = new CancellationTokenSource();
        try
        {
            var progress = new Progress<LoginProgress>(value => { StatusText = value.Message; AddLog(UiLogLevel.Information, value.Message); }); var result = await _login.ExecuteAsync(progress, _cancellation.Token);
            if (result.Succeeded) { ApplyLoginState(result.UserName); StatusText = "登录成功"; AddLog(UiLogLevel.Success, "登录状态已安全保存。"); }
            else { ApplyLoginState(null); StatusText = result.UserMessage ?? "登录失败"; AddLog(UiLogLevel.Error, StatusText); _prompts.ShowError(StatusText); }
        }
        catch (OperationCanceledException) { StatusText = "登录已取消"; AddLog(UiLogLevel.Warning, "用户取消了登录。"); }
        catch (Exception ex) { _logger.LogError(ex, "Login use case failed unexpectedly."); StatusText = "登录过程中发生错误，请查看日志"; AddLog(UiLogLevel.Error, StatusText); _prompts.ShowError(StatusText); }
        finally { _cancellation.Dispose(); _cancellation = null; IsBusy = false; }
    }
    private void ApplyLoginState(string? userName) { IsLoggedIn = !string.IsNullOrWhiteSpace(userName); LoginButtonText = IsLoggedIn ? $"你好，{userName}（点击注销）" : "未登录（点击登录）"; OnPropertyChanged(nameof(LoginStatusText)); }
    private void HandleBusinessActivity(object? sender, BusinessActivityEventArgs activity)
    {
        StatusText = activity.Message;
        AddLog(activity.Level, activity.Message);
        if (activity.Result?.Items is not null)
        {
            _successCount += activity.Result.Items.Count(item => item.Status is "成功" or "等待人工校验" or "等待人工确认");
            _failedCount += activity.Result.Items.Count(item => item.Status == "失败");
            OnPropertyChanged(nameof(TaskCountText));
        }
        if (activity.Running.HasValue)
            IsBusy = _cancellation is not null || Download.IsRunning || Upload.IsRunning || SoftwareChange.IsRunning;
    }
    private void AddLog(UiLogLevel level, string message) { Logs.Add(new LogEntryViewModel(DateTimeOffset.Now, level, message)); RaiseLogCommands(); }
    private string AllLogs() => string.Join(Environment.NewLine, Logs.Select(entry => entry.DisplayText));
    private void ClearLogs() { Logs.Clear(); RaiseLogCommands(); }
    private void CopyLogs() => _prompts.CopyText(AllLogs());
    private void ExportLogs() { if (_prompts.ExportText($"TBTool-{DateTime.Now:yyyyMMdd-HHmmss}.log", AllLogs())) AddLog(UiLogLevel.Success, "运行日志已导出。"); }
    private void RaiseLogCommands() { (ClearLogsCommand as RelayCommand)?.RaiseCanExecuteChanged(); (CopyLogsCommand as RelayCommand)?.RaiseCanExecuteChanged(); (ExportLogsCommand as RelayCommand)?.RaiseCanExecuteChanged(); }
    private void RaiseCommandStates() { (ToggleLoginCommand as AsyncCommand)?.RaiseCanExecuteChanged(); (CancelCommand as RelayCommand)?.RaiseCanExecuteChanged(); }
}
