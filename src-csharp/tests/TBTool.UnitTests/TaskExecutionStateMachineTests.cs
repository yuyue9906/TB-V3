using TBTool.Domain;
using Xunit;

namespace TBTool.UnitTests;

public sealed class TaskExecutionStateMachineTests
{
    [Fact]
    public void Pending_can_start()
    {
        Assert.True(TaskExecutionStateMachine.CanTransition(TaskExecutionState.Pending, TaskExecutionState.Running));
    }

    [Fact]
    public void Succeeded_cannot_return_to_running()
    {
        Assert.False(TaskExecutionStateMachine.CanTransition(TaskExecutionState.Succeeded, TaskExecutionState.Running));
    }
}
