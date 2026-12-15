using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using System.Text;
using Corex64;

// The file system is internal to the .NET worker, separate from the Python FS.
[SupportedOSPlatform("browser")]
public static partial class Mml
{
    private const string Work = "/song";
    public static void Main() { }

    [JSExport]
    public static void Initialize()
    {
        var assembly = typeof(Mml).Assembly;
        foreach (string name in assembly.GetManifestResourceNames())
        {
            string path = Path.Combine("/mml", name);
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            using var source = assembly.GetManifestResourceStream(name)!;
            using var file = File.Create(path);
            source.CopyTo(file);
        }
        Directory.CreateDirectory(Work);
        Environment.CurrentDirectory = Work;
    }

    [JSExport]
    public static void AddPcm(string name, byte[] wav)
    {
        if (name != Path.GetFileName(name) || name.Contains('\\') ||
            !name.EndsWith(".wav", StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("Expected a single WAV filename");
        File.WriteAllBytes(name, wav);
    }

    [JSExport]
    public static string Compile(string gwi)
    {
        File.WriteAllText("song.gwi", gwi.TrimStart('\uFEFF'), Encoding.UTF8);
        using var stdout = new StringWriter();
        using var stderr = new StringWriter();
        var savedOut = Console.Out;
        var savedErr = Console.Error;
        Console.SetOut(stdout);
        Console.SetError(stderr);
        try
        {
            // Same pinned mvc and PCM switch as the CLI. Nothing may exit the worker.
            _ = new mvcx64.mvc(["-p+", "song.gwi"]);
            return $"{stdout}{stderr}";
        }
        catch (Exception ex)
        {
            throw new InvalidOperationException($"mml2vgm: {ex.Message}\n{stdout}{stderr}", ex);
        }
        finally
        {
            Console.SetOut(savedOut);
            Console.SetError(savedErr);
        }
    }

    [JSExport]
    public static string Extension() => File.Exists("song.xgm") ? ".xgm" : ".vgm";

    [JSExport]
    public static byte[] Output() => File.ReadAllBytes("song" + Extension());

    [JSExport]
    public static void Clear()
    {
        msgBox.clear();
        foreach (string file in Directory.EnumerateFiles(Work)) File.Delete(file);
    }
}
