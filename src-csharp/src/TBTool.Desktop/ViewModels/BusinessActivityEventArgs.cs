using TBTool.Application;

namespace TBTool.Desktop.ViewModels;

public sealed record BusinessActivityEventArgs(LogLevel Level, string Message, bool? Running = null, OperationResult? Result = null);

public interface IBusinessOperationViewModel
{
    event EventHandler<BusinessActivityEventArgs>? Activity;
    bool IsRunning { get; }
    void Cancel();
}
