using Microsoft.Data.Sqlite;
using TBTool.Application;
using TBTool.Domain;

namespace TBTool.Infrastructure;

public sealed class SqliteTaskExecutionRepository(AppPaths paths) : ITaskExecutionRepository
{
    private string ConnectionString => new SqliteConnectionStringBuilder
    {
        DataSource = paths.DatabasePath,
        Mode = SqliteOpenMode.ReadWriteCreate,
        Pooling = false
    }.ToString();

    public async Task InitializeAsync(CancellationToken cancellationToken)
    {
        paths.EnsureCreated();
        await using var connection = new SqliteConnection(ConnectionString);
        await connection.OpenAsync(cancellationToken);
        await using var command = connection.CreateCommand();
        command.CommandText = """
            CREATE TABLE IF NOT EXISTS task_executions (
                task_id TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                message TEXT NULL,
                updated_at TEXT NOT NULL
            );
            """;
        await command.ExecuteNonQueryAsync(cancellationToken);
    }

    public async Task SaveStateAsync(TaskId taskId, TaskExecutionState state, string? message, CancellationToken cancellationToken)
    {
        await using var connection = new SqliteConnection(ConnectionString);
        await connection.OpenAsync(cancellationToken);
        await using var command = connection.CreateCommand();
        command.CommandText = """
            INSERT INTO task_executions(task_id, state, message, updated_at)
            VALUES ($id, $state, $message, $updated)
            ON CONFLICT(task_id) DO UPDATE SET state=$state, message=$message, updated_at=$updated;
            """;
        command.Parameters.AddWithValue("$id", taskId.Value);
        command.Parameters.AddWithValue("$state", state.ToString());
        command.Parameters.AddWithValue("$message", (object?)message ?? DBNull.Value);
        command.Parameters.AddWithValue("$updated", DateTimeOffset.UtcNow.ToString("O"));
        await command.ExecuteNonQueryAsync(cancellationToken);
    }
}
