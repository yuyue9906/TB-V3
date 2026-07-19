using Microsoft.Extensions.DependencyInjection;
using TBTool.Application;

namespace TBTool.Automation;

public static class ServiceCollectionExtensions
{
    public static IServiceCollection AddTbToolAutomation(this IServiceCollection services, TeambitionLoginOptions options)
    {
        services.AddSingleton(options);
        services.AddSingleton<IPlaywrightRuntime, PlaywrightRuntime>();
        services.AddSingleton<ITeambitionBrowserSessionManager, BrowserSessionManager>();
        services.AddSingleton<ILoginAutomation, PlaywrightLoginAutomation>();
        services.AddSingleton<ILoginUseCase, LoginUseCase>();
        services.AddSingleton<AutomationDiagnosticCollector>();
        services.AddTransient<IDownloadProjectsUseCase, DownloadProjectsUseCase>();
        services.AddSingleton<ManualReviewSessionRegistry>();
        services.AddTransient<IUploadProjectsUseCase, UploadProjectsUseCase>();
        services.AddTransient<ISoftwareChangeUseCase, SoftwareChangeUseCase>();
        return services;
    }
}
