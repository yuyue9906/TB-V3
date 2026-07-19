namespace TBTool.Domain;

public enum TaskExecutionState
{
    Pending,
    Running,
    WaitingForManualReview,
    Succeeded,
    Failed,
    Cancelling,
    Cancelled
}

public sealed record ProjectVersion
{
    public string Value { get; }

    public ProjectVersion(string value)
    {
        if (string.IsNullOrWhiteSpace(value))
            throw new ArgumentException("Project version cannot be empty.", nameof(value));
        Value = value.Trim();
    }
}

public sealed record TaskId
{
    public string Value { get; }

    public TaskId(string value)
    {
        if (string.IsNullOrWhiteSpace(value))
            throw new ArgumentException("Task id cannot be empty.", nameof(value));
        Value = value.Trim();
    }
}

public static class TaskExecutionStateMachine
{
    public static bool CanTransition(TaskExecutionState from, TaskExecutionState to) =>
        (from, to) switch
        {
            (TaskExecutionState.Pending, TaskExecutionState.Running) => true,
            (TaskExecutionState.Running, TaskExecutionState.WaitingForManualReview) => true,
            (TaskExecutionState.Running, TaskExecutionState.Succeeded) => true,
            (TaskExecutionState.Running, TaskExecutionState.Failed) => true,
            (TaskExecutionState.Running, TaskExecutionState.Cancelling) => true,
            (TaskExecutionState.Cancelling, TaskExecutionState.Cancelled) => true,
            (TaskExecutionState.WaitingForManualReview, TaskExecutionState.Running) => true,
            (TaskExecutionState.WaitingForManualReview, TaskExecutionState.Succeeded) => true,
            (TaskExecutionState.WaitingForManualReview, TaskExecutionState.Failed) => true,
            _ => false
        };
}
