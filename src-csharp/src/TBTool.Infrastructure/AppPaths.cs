namespace TBTool.Infrastructure;

public sealed record AppPaths(
    string InstallDirectory,
    string RoamingDirectory,
    string LocalDirectory,
    string UpdateDirectory,
    string DatabasePath,
    string LogDirectory,
    string DiagnosticDirectory,
    string CredentialDirectory,
    string LoginStatePath)
{
    public static AppPaths Create(string? installDirectory = null, string? localRoot = null, string? roamingRoot = null)
    {
        var local = localRoot ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TBTool");
        var roaming = roamingRoot ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "TBTool");
        var install = installDirectory ?? AppContext.BaseDirectory;
        var credentials = Path.Combine(roaming, "credentials");
        return new AppPaths(install, roaming, local, Path.Combine(local, "updates"), Path.Combine(local, "tbtool.db"), Path.Combine(local, "logs"), Path.Combine(local, "diagnostics"), credentials, Path.Combine(credentials, "teambition.state"));
    }

    public void EnsureCreated()
    {
        foreach (var directory in new[] { RoamingDirectory, LocalDirectory, UpdateDirectory, LogDirectory, DiagnosticDirectory, CredentialDirectory })
            Directory.CreateDirectory(directory);
    }
}
