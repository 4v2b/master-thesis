namespace ClientsOrchestrator;

// Detection-difficulty tiers. Results should be reported per tier, not as one accuracy.
public enum Tier
{
    Http,            // plain HTTP libraries
    SpoofedHttp,     // HTTP clients imitating Chrome headers / TLS (no JS)
    BrowserIdle,     // real browser, loads the page and does nothing
    BrowserScripted, // real browser, scripted input (machine-like timing)
    BrowserHumanlike // stealth patches + curved, irregular mouse movement
}

public sealed record BotRun(string SessionId, string ClientType, string Url, string Locale);

// Family is the grouping key for leave-one-family-out validation.
public sealed record BotProfile(string ClientType, string Family, Tier Tier, Func<BotRun, Task> Run);

public static class Catalog
{
    static BotProfile P(string type, string family, Tier tier, Func<BotRun, Task> run) =>
        new(type, family, tier, run);

    static Func<BotRun, Task> Pw(PwBrowser b, bool headless, Input input, bool stealth = false) =>
        r => PlaywrightBot.RunAsync(r, new PwOptions(b, headless, input, stealth));

    static Func<BotRun, Task> Sel(bool headless, Input input) =>
        r => SeleniumBot.RunAsync(r, headless, input);

    static Func<BotRun, Task> Py(string script) =>
        r => ExternalBot.ScriptAsync(ExternalBot.PythonExe, script, r);

    static Func<BotRun, Task> PyMode(string mode) =>
        r => ExternalBot.ScriptAsync(ExternalBot.PythonExe, "python_clients.py", r, mode);

    static Func<BotRun, Task> Pup(string mode) =>
        r => ExternalBot.ScriptAsync(ExternalBot.NodeExe, "puppeteer_client.js", r, mode);

    public static IReadOnlyList<BotProfile> All { get; } = new[]
    {
        // ---- Tier: Http
        P("curl",            "curl",       Tier.Http, ExternalBot.CurlAsync),
        P("httpclient",      "httpclient", Tier.Http, ExternalBot.HttpClientAsync),
        P("python-requests", "requests",   Tier.Http, Py("python_client.py")),
        P("scrapy",          "scrapy",     Tier.Http, Py("scrapy_client.py")),

        // ---- Tier: SpoofedHttp (isolates the network layer: Chrome-like headers/TLS, no JS)
        P("requests-chrome-headers", "requests",  Tier.SpoofedHttp, PyMode("requests-chrome")),
        P("curl-cffi-chrome",        "curl_cffi", Tier.SpoofedHttp, PyMode("curl-cffi-chrome")),

        // ---- Tier: BrowserIdle (same TLS as real Chrome, no input)
        P("playwright-chrome-headless-idle",  "playwright", Tier.BrowserIdle, Pw(PwBrowser.Chromium, true,  Input.None)),
        P("playwright-chrome-headed-idle",    "playwright", Tier.BrowserIdle, Pw(PwBrowser.Chromium, false, Input.None)),
        P("playwright-firefox-headless-idle", "playwright", Tier.BrowserIdle, Pw(PwBrowser.Firefox,  true,  Input.None)),
        P("selenium-chrome-headless-idle",    "selenium",   Tier.BrowserIdle, Sel(true,  Input.None)),
        P("selenium-chrome-headed-idle",      "selenium",   Tier.BrowserIdle, Sel(false, Input.None)),
        P("puppeteer-chrome-headless-idle",   "puppeteer",  Tier.BrowserIdle, Pup("idle")),

        // ---- Tier: BrowserScripted
        P("playwright-chrome-headless-hover",   "playwright", Tier.BrowserScripted, Pw(PwBrowser.Chromium, true,  Input.Hover)),
        P("playwright-chrome-headless-click",   "playwright", Tier.BrowserScripted, Pw(PwBrowser.Chromium, true,  Input.ElementClick)),
        P("playwright-chrome-headless-jsclick", "playwright", Tier.BrowserScripted, Pw(PwBrowser.Chromium, true,  Input.JsClick)),
        P("playwright-chrome-headed-linear",    "playwright", Tier.BrowserScripted, Pw(PwBrowser.Chromium, false, Input.LinearMouse)),
        P("selenium-chrome-headless-click",     "selenium",   Tier.BrowserScripted, Sel(true, Input.ElementClick)),
        P("selenium-chrome-headless-jsclick",   "selenium",   Tier.BrowserScripted, Sel(true, Input.JsClick)),
        P("puppeteer-chrome-headless-click",    "puppeteer",  Tier.BrowserScripted, Pup("click")),

        // ---- Tier: BrowserHumanlike
        P("playwright-chrome-headless-stealth-bezier", "playwright", Tier.BrowserHumanlike, Pw(PwBrowser.Chromium, true,  Input.BezierMouse, stealth: true)),
        P("playwright-chrome-headed-stealth-bezier",   "playwright", Tier.BrowserHumanlike, Pw(PwBrowser.Chromium, false, Input.BezierMouse, stealth: true)),
        P("puppeteer-stealth-ghostcursor",             "puppeteer",  Tier.BrowserHumanlike, Pup("stealth-ghost"))
    };

    public static IReadOnlyList<BotProfile> Puppeteer { get; } = new[]
    {
        P("puppeteer-stealth-ghostcursor", "puppeteer", Tier.BrowserHumanlike, Pup("stealth-ghost"))
    };
}

public static class Orchestrator
{
    const string BaseUrl = "https://dionaea.garden";

    // Random locales.
    static readonly string[] Locales = { "en-US", "uk-UA" };

    static string BuildUrl(string id, string clientType) =>
        $"{BaseUrl}/?session_id={Uri.EscapeDataString(id)}" +
        $"&client_type={Uri.EscapeDataString(clientType)}&label=nonhuman";

    public static async Task RunAsync(
        IEnumerable<BotProfile> profiles,
        int perProfile,
        int parallelism = 1,
        string runsLogPath = "runs.csv")
    {
        // Shuffled order - otherwise all curl runs happen before playwright runs.
        var rng = new Random();
        var plan = profiles
            .SelectMany(p => Enumerable.Repeat(p, perProfile))
            .OrderBy(_ => rng.Next())
            .ToList();

        if (!File.Exists(runsLogPath))
            File.WriteAllText(runsLogPath, "session_id,client_type,family,tier,started_utc,ok,error\n");

        var logLock = new object();
        using var gate = new SemaphoreSlim(parallelism);
        var done = 0;

        var tasks = plan.Select(async profile =>
        {
            await gate.WaitAsync();
            try
            {
                await Task.Delay(Random.Shared.Next(200, 1500)); // jitter between launches

                var id = Guid.NewGuid().ToString("N")[..12];
                var run = new BotRun(
                    id,
                    profile.ClientType,
                    BuildUrl(id, profile.ClientType),
                    Locales[Random.Shared.Next(Locales.Length)]);

                var started = DateTime.UtcNow;
                var ok = "True";
                var error = "";

                try { await profile.Run(run); }
                catch (Exception ex)
                {
                    ok = "False";
                    error = ex.Message.Replace("\"", "'").Replace("\r", " ").Replace("\n", " ");
                }

                // runs.csv for join with dataset.csv on session_id .
                lock (logLock)
                {
                    File.AppendAllText(runsLogPath,
                        $"{id},{profile.ClientType},{profile.Family},{profile.Tier},{started:O},{ok},\"{error}\"\n");
                }

                Console.WriteLine($"[{Interlocked.Increment(ref done)}/{plan.Count}] {profile.ClientType}: {ok}");
            }
            finally
            {
                gate.Release();
            }
        }).ToList();

        await Task.WhenAll(tasks);
    }
}
