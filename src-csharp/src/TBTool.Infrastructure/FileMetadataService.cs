using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using TBTool.Application;

namespace TBTool.Infrastructure;

public sealed class FileMetadataService : IFileMetadataService
{
    public async Task<string> BuildUploadDescriptionAsync(IReadOnlyList<string> filePaths, CancellationToken cancellationToken)
    {
        var builder = new StringBuilder();
        foreach (var path in filePaths)
        {
            cancellationToken.ThrowIfCancellationRequested();
            await using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 81920, FileOptions.Asynchronous | FileOptions.SequentialScan);
            var hash = await MD5.HashDataAsync(stream, cancellationToken);
            var info = new FileInfo(path);
            builder.AppendLine(info.Name);
            builder.Append("文件大小： ").Append(info.Length.ToString(CultureInfo.InvariantCulture)).AppendLine(" 字节");
            builder.Append("创建日期： ").AppendLine(info.CreationTime.ToString("yyyy年MM月dd日 HH:mm:ss", CultureInfo.InvariantCulture));
            builder.Append("哈希值(MD5)： ").AppendLine(Convert.ToHexString(hash));
            builder.AppendLine(new string('-', 20));
        }
        return builder.ToString().TrimEnd();
    }
}
