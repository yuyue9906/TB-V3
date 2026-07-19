using System.Windows.Input;
using Microsoft.Extensions.Logging;
using TBTool.Application;
using TBTool.Desktop.Services;

namespace TBTool.Desktop.ViewModels;

public sealed class DownloadViewModel : ViewModelBase, IBusinessOperationViewModel
{
    private readonly IFileSelectionService _files;
    private readonly IDownloadProjectsUseCase? _useCase;
    private readonly ILogger<DownloadViewModel>? _logger;
    private DateTime _selectedDate = DateTime.Today;
    private string _downloadPath = string.Empty;
    private string _currentStep = "等待开始";
    private double _progress;
    private int _successCount;
    private int _skippedCount;
    private int _failedCount;
    private bool _isRunning;
    private CancellationTokenSource? _cancellation;

    public DownloadViewModel(
        IFileSelectionService files,
        IDownloadProjectsUseCase? useCase = null,
        ILogger<DownloadViewModel>? logger = null)
    {
        _files = files;
        _useCase = useCase;
        _logger = logger;
        UseTodayCommand = new RelayCommand(() => SelectedDate = DateTime.Today);
        BrowseCommand = new RelayCommand(Browse, () => !IsRunning);
        StartCommand = new AsyncCommand(StartAsync, () => CanStart);
    }

    public event EventHandler<BusinessActivityEventArgs>? Activity;
    public DateTime DisplayDateStart => new(DateTime.Today.Year, 1, 1);
    public DateTime DisplayDateEnd => new(DateTime.Today.Year, 12, 31);
    public bool IsBusinessAvailable => _useCase is not null;
    public bool CanStart => IsBusinessAvailable && !IsRunning && !string.IsNullOrWhiteSpace(DownloadPath);
    public string AvailabilityText => IsBusinessAvailable ? string.Empty : "下载业务用例尚未接入";
    public ICommand UseTodayCommand { get; }
    public ICommand BrowseCommand { get; }
    public ICommand StartCommand { get; }
    public DateTime SelectedDate { get => _selectedDate; set => SetProperty(ref _selectedDate, value < DisplayDateStart ? DisplayDateStart : value > DisplayDateEnd ? DisplayDateEnd : value); }
    public string DownloadPath { get => _downloadPath; set { if (SetProperty(ref _downloadPath, value)) RaiseCommands(); } }
    public string CurrentStep { get => _currentStep; set => SetProperty(ref _currentStep, value); }
    public double Progress { get => _progress; set => SetProperty(ref _progress, Math.Clamp(value, 0, 100)); }
    public int SuccessCount { get => _successCount; private set => SetProperty(ref _successCount, value); }
    public int SkippedCount { get => _skippedCount; private set => SetProperty(ref _skippedCount, value); }
    public int FailedCount { get => _failedCount; private set => SetProperty(ref _failedCount, value); }
    public bool IsRunning { get => _isRunning; private set { if (SetProperty(ref _isRunning, value)) RaiseCommands(); } }

    public void Cancel() => _cancellation?.Cancel();

    private async Task StartAsync()
    {
        if (_useCase is null)
            return;
        IsRunning = true;
        _cancellation = new CancellationTokenSource();
        Activity?.Invoke(this, new(LogLevel.Information, "下载任务已启动。", Running: true));
        try
        {
            var progress = new Progress<TaskProgress>(value =>
            {
                CurrentStep = value.Step;
                Progress = value.Total <= 0 ? 0 : value.Completed * 100d / value.Total;
                Activity?.Invoke(this, new(LogLevel.Information, value.Message is null ? value.Step : $"{value.Step}：{value.Message}"));
            });
            var result = await _useCase.ExecuteAsync(new(DateOnly.FromDateTime(SelectedDate), DownloadPath.Trim()), progress, _cancellation.Token);
            ApplyResult(result);
            Activity?.Invoke(this, new(result.Succeeded ? LogLevel.Success : LogLevel.Error, result.UserMessage ?? (result.Succeeded ? "下载完成。" : "下载失败。"), Result: result));
        }
        catch (OperationCanceledException)
        {
            CurrentStep = "已取消";
            Activity?.Invoke(this, new(LogLevel.Warning, "下载任务已取消。"));
        }
        catch (Exception ex)
        {
            _logger?.LogError(ex, "Unhandled download workflow error.");
            CurrentStep = "下载异常终止";
            Activity?.Invoke(this, new(LogLevel.Error, "下载流程异常终止，请查看诊断信息或联系技术支持。"));
        }
        finally
        {
            _cancellation.Dispose();
            _cancellation = null;
            IsRunning = false;
            Activity?.Invoke(this, new(LogLevel.Information, CurrentStep, Running: false));
        }
    }

    private void ApplyResult(OperationResult result)
    {
        SuccessCount = result.Items?.Count(item => item.Status == "成功") ?? 0;
        SkippedCount = result.Items?.Count(item => item.Status == "跳过") ?? 0;
        FailedCount = result.Items?.Count(item => item.Status == "失败") ?? 0;
        Progress = 100;
        CurrentStep = result.Succeeded ? "任务完成" : "任务完成但存在失败项";
    }

    private void Browse()
    {
        var path = _files.SelectFolder("选择下载保存路径", DownloadPath);
        if (!string.IsNullOrWhiteSpace(path)) DownloadPath = path;
    }

    private void RaiseCommands()
    {
        OnPropertyChanged(nameof(CanStart));
        (StartCommand as AsyncCommand)?.RaiseCanExecuteChanged();
        (BrowseCommand as RelayCommand)?.RaiseCanExecuteChanged();
    }
}
