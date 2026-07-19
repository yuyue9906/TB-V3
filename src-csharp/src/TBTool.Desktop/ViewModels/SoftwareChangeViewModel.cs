using System.Windows.Input;
using TBTool.Application;

namespace TBTool.Desktop.ViewModels;

public sealed class SoftwareChangeViewModel : ViewModelBase, IBusinessOperationViewModel
{
    private readonly ISoftwareChangeUseCase? _useCase;
    private string _taskTitle = string.Empty;
    private string _projectNumber = string.Empty;
    private string _iterationText = string.Empty;
    private string _currentStep = "等待开始";
    private string _resultMessage = "尚未执行";
    private double _progress;
    private bool _isRunning;
    private CancellationTokenSource? _cancellation;

    public SoftwareChangeViewModel(ISoftwareChangeUseCase? useCase = null)
    {
        _useCase = useCase;
        StartCommand = new AsyncCommand(StartAsync, () => CanStart);
        CancelCommand = new RelayCommand(Cancel, () => IsRunning);
    }

    public event EventHandler<BusinessActivityEventArgs>? Activity;
    public ICommand StartCommand { get; }
    public ICommand CancelCommand { get; }
    public bool IsBusinessAvailable => _useCase is not null;
    public bool CanStart => IsBusinessAvailable && !IsRunning && IsInputValid;
    public bool IsInputValid => !string.IsNullOrWhiteSpace(TaskTitle) && !string.IsNullOrWhiteSpace(ProjectNumber) && !string.IsNullOrWhiteSpace(IterationText);
    public string AvailabilityText => IsBusinessAvailable ? string.Empty : "软件变更自动化用例尚未接入";
    public string TaskTitle { get => _taskTitle; set { if (SetProperty(ref _taskTitle, value)) RaiseValidation(); } }
    public string ProjectNumber { get => _projectNumber; set { if (SetProperty(ref _projectNumber, value)) RaiseValidation(); } }
    public string IterationText { get => _iterationText; set { if (SetProperty(ref _iterationText, value)) RaiseValidation(); } }
    public string TaskTitleError => string.IsNullOrWhiteSpace(TaskTitle) ? "请填写任务标题" : string.Empty;
    public string ProjectNumberError => string.IsNullOrWhiteSpace(ProjectNumber) ? "请填写项目号" : string.Empty;
    public string IterationTextError => string.IsNullOrWhiteSpace(IterationText) ? "请填写迭代匹配文本" : string.Empty;
    public string CurrentStep { get => _currentStep; set => SetProperty(ref _currentStep, value); }
    public string ResultMessage { get => _resultMessage; set => SetProperty(ref _resultMessage, value); }
    public double Progress { get => _progress; set => SetProperty(ref _progress, Math.Clamp(value, 0, 100)); }
    public bool IsRunning { get => _isRunning; private set { if (SetProperty(ref _isRunning, value)) RaiseValidation(); } }

    public void Cancel() => _cancellation?.Cancel();

    private async Task StartAsync()
    {
        if (_useCase is null)
            return;
        IsRunning = true;
        _cancellation = new CancellationTokenSource();
        ResultMessage = "正在填写软件变更表单";
        Activity?.Invoke(this, new(LogLevel.Information, ResultMessage, Running: true));
        try
        {
            var progress = new Progress<TaskProgress>(value =>
            {
                CurrentStep = value.Step;
                Progress = value.Total <= 0 ? 0 : value.Completed * 100d / value.Total;
                Activity?.Invoke(this, new(LogLevel.Information, value.Step));
            });
            var result = await _useCase.ExecuteAsync(new(TaskTitle.Trim(), ProjectNumber.Trim(), IterationText.Trim()), progress, _cancellation.Token);
            Progress = result.Succeeded ? 100 : Progress;
            ResultMessage = result.UserMessage ?? (result.Succeeded ? "表单填写完成" : "表单填写失败");
            Activity?.Invoke(this, new(result.Succeeded ? LogLevel.Success : LogLevel.Error, ResultMessage, Result: result));
        }
        catch (OperationCanceledException)
        {
            CurrentStep = "已取消";
            ResultMessage = "软件变更操作已取消";
            Activity?.Invoke(this, new(LogLevel.Warning, ResultMessage));
        }
        finally
        {
            _cancellation.Dispose();
            _cancellation = null;
            IsRunning = false;
            Activity?.Invoke(this, new(LogLevel.Information, ResultMessage, Running: false));
        }
    }

    private void RaiseValidation()
    {
        OnPropertyChanged(nameof(IsInputValid)); OnPropertyChanged(nameof(CanStart)); OnPropertyChanged(nameof(TaskTitleError)); OnPropertyChanged(nameof(ProjectNumberError)); OnPropertyChanged(nameof(IterationTextError));
        (StartCommand as AsyncCommand)?.RaiseCanExecuteChanged();
        (CancelCommand as RelayCommand)?.RaiseCanExecuteChanged();
    }
}
