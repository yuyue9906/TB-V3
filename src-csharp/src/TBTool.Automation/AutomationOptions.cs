namespace TBTool.Automation;

public sealed class AutomationOptions
{
    public TimeSpan NavigationTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan ActionTimeout { get; init; } = TimeSpan.FromSeconds(10);
    public int MaxAttempts { get; init; } = 3;
}

public sealed class TeambitionLoginOptions
{
    public bool Headless { get; init; }
    public Uri LoginUri { get; init; } = new("https://www.teambition.com/login");
    public Uri TaskUri { get; init; } = new("https://www.teambition.com/organization/6332aedbf2f7a37b02722d7c/task/my");
    public Uri ProjectHomeUri { get; init; } = new("https://www.teambition.com/organization/6332aedbf2f7a37b02722d7c/my");
    public IReadOnlyList<Uri> UserApiUris { get; init; } =
    [
        new("https://www.teambition.com/api/users/me"),
        new("https://www.teambition.com/api/v2/users/me")
    ];
    public TimeSpan LoginTimeout { get; init; } = TimeSpan.FromMinutes(10);
    public TimeSpan PollInterval { get; init; } = TimeSpan.FromSeconds(1);
    public TimeSpan UserNameGracePeriod { get; init; } = TimeSpan.FromSeconds(3);
    public TimeSpan SessionValidationDelay { get; init; } = TimeSpan.FromSeconds(2);
    public TimeSpan SessionNavigationTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan SessionActionTimeout { get; init; } = TimeSpan.FromSeconds(10);
    public int SessionViewportWidth { get; init; } = 1920;
    public int SessionViewportHeight { get; init; } = 1080;
    public string DiagnosticDirectory { get; init; } = Path.Combine(Path.GetTempPath(), "TBTool", "diagnostics");
}
