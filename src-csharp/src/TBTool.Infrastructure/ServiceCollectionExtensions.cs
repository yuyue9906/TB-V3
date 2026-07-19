using Microsoft.Extensions.DependencyInjection;
using TBTool.Application;

namespace TBTool.Infrastructure;

public static class ServiceCollectionExtensions
{
    public static IServiceCollection AddTbToolInfrastructure(this IServiceCollection services, AppPaths paths)
    {
        services.AddSingleton(paths);
        services.AddSingleton<ITaskExecutionRepository, SqliteTaskExecutionRepository>();
        services.AddSingleton<ISecureLoginStateStore, DpapiLoginStateStore>();
        services.AddSingleton<IProjectWorkspaceService, FileSystemProjectWorkspaceService>();
        services.AddSingleton<IUploadInputScanner, UploadInputScanner>();
        services.AddSingleton<IFileMetadataService, FileMetadataService>();
        services.AddSingleton<IProjectPostProcessingService, ProjectPostProcessingService>();
        return services;
    }
}
