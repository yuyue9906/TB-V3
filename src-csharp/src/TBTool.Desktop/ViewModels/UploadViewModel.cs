using System.Collections.ObjectModel;
using System.Globalization;
using System.IO;
using System.Windows.Input;
using TBTool.Application;
using TBTool.Desktop.Services;

namespace TBTool.Desktop.ViewModels;

public sealed class UploadItemViewModel(string path) : ViewModelBase
{
    private string _status = "等待";
    public string Name { get; } = global::System.IO.Path.GetFileName(path.TrimEnd(global::System.IO.Path.DirectorySeparatorChar, global::System.IO.Path.AltDirectorySeparatorChar));
    public string Path { get; } = path;
    public string Kind { get; } = Directory.Exists(path) ? "文件夹" : "文件";
    public string Status { get => _status; set => SetProperty(ref _status, value); }
}

public sealed class UploadViewModel : ViewModelBase, IBusinessOperationViewModel
{
    private readonly IFileSelectionService _files;
    private readonly IUploadProjectsUseCase? _useCase;
    private string _actualHours = string.Empty;
    private string _validationMessage = "请输入 0 到 999.9 之间的实际工时，最多一位小数";
    private double _progress;
    private bool _isRunning;
    private CancellationTokenSource? _cancellation;

    public UploadViewModel(IFileSelectionService files, IUploadProjectsUseCase? useCase = null)
    {
        _files = files;
        _useCase = useCase;
        AddFilesCommand = new RelayCommand(AddFiles, () => !IsRunning);
        AddFolderCommand = new RelayCommand(AddFolder, () => !IsRunning);
        ClearCommand = new RelayCommand(Clear, () => Items.Count > 0 && !IsRunning);
        StartCommand = new AsyncCommand(StartAsync, () => CanStart);
    }

    public event EventHandler<BusinessActivityEventArgs>? Activity;
    public ObservableCollection<UploadItemViewModel> Items { get; } = [];
    public ICommand AddFilesCommand { get; }
    public ICommand AddFolderCommand { get; }
    public ICommand ClearCommand { get; }
    public ICommand StartCommand { get; }
    public bool IsBusinessAvailable => _useCase is not null;
    public bool IsHoursValid => TryParseHours(out _);
    public bool CanStart => IsBusinessAvailable && !IsRunning && Items.Count > 0 && IsHoursValid;
    public bool CanContinueAddingDuringManualReview => true;
    public string AvailabilityText => IsBusinessAvailable ? string.Empty : "上传业务用例尚未接入";
    public string ActualHours { get => _actualHours; set { if (SetProperty(ref _actualHours, value)) { ValidationMessage = string.IsNullOrWhiteSpace(value) || IsHoursValid ? string.Empty : "请输入 0 到 999.9 之间的数字，最多一位小数"; RaiseStates(); } } }
    public string ValidationMessage { get => _validationMessage; private set => SetProperty(ref _validationMessage, value); }
    public double Progress { get => _progress; set => SetProperty(ref _progress, Math.Clamp(value, 0, 100)); }
    public bool IsRunning { get => _isRunning; private set { if (SetProperty(ref _isRunning, value)) RaiseStates(); } }

    public void AddPaths(IEnumerable<string> paths)
    {
        foreach (var path in paths.Where(value => !string.IsNullOrWhiteSpace(value) && (File.Exists(value) || Directory.Exists(value))).Distinct(StringComparer.OrdinalIgnoreCase))
            if (!Items.Any(item => string.Equals(item.Path, path, StringComparison.OrdinalIgnoreCase))) Items.Add(new UploadItemViewModel(path));
        RaiseStates();
    }

    public void Cancel() => _cancellation?.Cancel();

    private async Task StartAsync()
    {
        if (_useCase is null || !TryParseHours(out var hours))
            return;
        IsRunning = true;
        _cancellation = new CancellationTokenSource();
        foreach (var item in Items) item.Status = "上传中";
        Activity?.Invoke(this, new(LogLevel.Information, "上传自动化已启动。", Running: true));
        try
        {
            var progress = new Progress<TaskProgress>(value =>
            {
                Progress = value.Total <= 0 ? 0 : value.Completed * 100d / value.Total;
                Activity?.Invoke(this, new(LogLevel.Information, value.Message is null ? value.Step : $"{value.Step}：{value.Message}"));
            });
            var result = await _useCase.ExecuteAsync(new(Items.Select(item => item.Path).ToArray(), hours), progress, _cancellation.Token);
            for (var index = 0; index < Items.Count; index++)
                Items[index].Status = result.Items is not null && index < result.Items.Count ? result.Items[index].Status : result.Succeeded ? "成功" : "失败";
            Progress = result.Succeeded ? 100 : Progress;
            Activity?.Invoke(this, new(result.Succeeded ? LogLevel.Success : LogLevel.Error, result.UserMessage ?? (result.Succeeded ? "上传填写完成。" : "上传失败。"), Result: result));
        }
        catch (OperationCanceledException)
        {
            foreach (var item in Items.Where(item => item.Status == "上传中")) item.Status = "已取消";
            Activity?.Invoke(this, new(LogLevel.Warning, "上传任务已取消。"));
        }
        finally
        {
            _cancellation.Dispose();
            _cancellation = null;
            IsRunning = false;
            Activity?.Invoke(this, new(LogLevel.Information, "上传操作已释放。", Running: false));
        }
    }

    private void AddFiles() => AddPaths(_files.SelectFiles("选择待上传文件"));
    private void AddFolder() { var folder = _files.SelectFolder("选择待上传文件夹"); if (folder is not null) AddPaths([folder]); }
    private void Clear() { Items.Clear(); RaiseStates(); }
    private bool TryParseHours(out decimal hours) => decimal.TryParse(ActualHours, NumberStyles.Number, CultureInfo.CurrentCulture, out hours) && hours >= 0 && hours <= 999.9m && decimal.Round(hours, 1) == hours;
    private void RaiseStates()
    {
        OnPropertyChanged(nameof(IsHoursValid));
        OnPropertyChanged(nameof(CanStart));
        (StartCommand as AsyncCommand)?.RaiseCanExecuteChanged();
        (ClearCommand as RelayCommand)?.RaiseCanExecuteChanged();
        (AddFilesCommand as RelayCommand)?.RaiseCanExecuteChanged();
        (AddFolderCommand as RelayCommand)?.RaiseCanExecuteChanged();
    }
}
