using System.Diagnostics;

namespace ClientsOrchestrator;

public static class ExternalBot
{
    public const string NodeExe = "node";

    // bin/Debug/netX/ -> project directory (where the scripts live)
    static readonly string ProjectDir =
        Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", ".."));

    public static readonly string PythonExe =
        Path.Combine(ProjectDir, ".venv", "Scripts", "python.exe");

    static readonly HttpClient Http = new();

    public static async Task CurlAsync(BotRun r)
    {
        var psi = NewProcess("curl");
        psi.ArgumentList.Add("-s");
        psi.ArgumentList.Add("-o");
        psi.ArgumentList.Add(OperatingSystem.IsWindows() ? "NUL" : "/dev/null");
        psi.ArgumentList.Add(r.Url);

        await RunProcessAsync(psi, "curl");
    }

    public static async Task HttpClientAsync(BotRun r)
    {
        using var response = await Http.GetAsync(r.Url);
        response.EnsureSuccessStatusCode();
    }

    // Script arguments: <url> <locale> [extra...]
    public static Task ScriptAsync(string exe, string script, BotRun r, params string[] extra)
    {
        var psi = NewProcess(exe);
        psi.WorkingDirectory = ProjectDir;
        psi.ArgumentList.Add(Path.Combine(ProjectDir, script));
        psi.ArgumentList.Add(r.Url);
        psi.ArgumentList.Add(r.Locale);

        foreach (var e in extra)
            psi.ArgumentList.Add(e);

        return RunProcessAsync(psi, script);
    }

    static ProcessStartInfo NewProcess(string fileName) => new(fileName)
    {
        UseShellExecute = false,
        RedirectStandardOutput = true,
        RedirectStandardError = true,
        CreateNoWindow = true
    };

    static async Task RunProcessAsync(ProcessStartInfo psi, string name)
    {
        using var process = Process.Start(psi)!;

        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = process.StandardError.ReadToEndAsync();

        await process.WaitForExitAsync();
        await Task.WhenAll(stdout, stderr);

        if (process.ExitCode != 0)
            throw new Exception($"{name} exited with {process.ExitCode}: {stderr.Result}");
    }
}
