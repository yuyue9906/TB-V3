namespace TBTool.Desktop.ViewModels;
public enum LogLevel { Information, Success, Warning, Error }
public sealed record LogEntryViewModel(DateTimeOffset Timestamp, LogLevel Level, string Message)
{
    public string LevelText => Level switch { LogLevel.Success => "成功", LogLevel.Warning => "警告", LogLevel.Error => "错误", _ => "信息" };
    public string DisplayText => $"{Timestamp:HH:mm:ss} [{LevelText}] {Message}";
}
