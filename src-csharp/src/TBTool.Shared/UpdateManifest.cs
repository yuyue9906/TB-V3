namespace TBTool.Shared;

public sealed record UpdateManifest(
    string Version,
    string MinimumSupportedVersion,
    string Channel,
    bool Mandatory,
    string ReleaseNotes,
    Uri PackageUri,
    long PackageSize,
    string Sha256,
    string Signature,
    DateTimeOffset PublishedAt);

public sealed record ClientHeartbeat(
    string ClientId,
    string AppVersion,
    DateTimeOffset SentAt,
    string Platform);
