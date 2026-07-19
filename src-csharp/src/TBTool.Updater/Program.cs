namespace TBTool.Updater;

internal static class Program
{
    public static int Main(string[] args)
    {
        Console.Error.WriteLine("TBTool.Updater foundation is not yet configured for production updates.");
        return args.Length == 0 ? 2 : 0;
    }
}
