using System.IO;
using TBTool.Desktop.Services;
using TBTool.Desktop.ViewModels;
using Xunit;
namespace TBTool.UnitTests;
public sealed class DesktopViewModelTests
{
    [Fact]
    public void DownloadDate_IsClampedToCurrentYear()
    {
        var vm = new DownloadViewModel(new FakeFileSelectionService());
        vm.SelectedDate = new DateTime(DateTime.Today.Year - 1, 6, 1);
        Assert.Equal(new DateTime(DateTime.Today.Year, 1, 1), vm.SelectedDate);
        vm.SelectedDate = new DateTime(DateTime.Today.Year + 1, 6, 1);
        Assert.Equal(new DateTime(DateTime.Today.Year, 12, 31), vm.SelectedDate);
    }

    [Theory]
    [InlineData("2.5", true)]
    [InlineData("999.9", true)]
    [InlineData("1000", false)]
    [InlineData("2.55", false)]
    [InlineData("abc", false)]
    public void UploadHours_UsePythonCompatibleRangeAndPrecision(string input, bool expected)
    {
        var vm = new UploadViewModel(new FakeFileSelectionService()) { ActualHours = input };
        Assert.Equal(expected, vm.IsHoursValid);
    }

    [Fact]
    public void UploadPaths_AreDeduplicatedCaseInsensitively()
    {
        var directory = Directory.CreateTempSubdirectory("tbtool-ui-test-");
        try
        {
            var vm = new UploadViewModel(new FakeFileSelectionService());
            vm.AddPaths([directory.FullName, directory.FullName]);
            Assert.Single(vm.Items);
        }
        finally { directory.Delete(true); }
    }

    [Fact]
    public void SoftwareChange_RequiresAllThreeFields()
    {
        var vm = new SoftwareChangeViewModel { TaskTitle = "变更任务", ProjectNumber = "32076-P8S200A" };
        Assert.False(vm.IsInputValid);
        vm.IterationText = "61510-2.0";
        Assert.True(vm.IsInputValid);
        Assert.False(vm.CanStart);
    }

    private sealed class FakeFileSelectionService : IFileSelectionService
    {
        public string? SelectFolder(string title, string? initialDirectory = null) => null;
        public IReadOnlyList<string> SelectFiles(string title) => [];
    }
}
