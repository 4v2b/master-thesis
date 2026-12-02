using Microsoft.Playwright;

namespace ClientsOrchestrator;

// How the scripted bot delivers input. The protocol is identical for all .
public enum Input
{
    None,         // load and wait only
    Hover,        // library hover over targets (mousemove, no clicks)
    ElementClick, // library click(): trusted events, pointer jumps to element
    JsClick,      // element.click() in page JS: untrusted events
    LinearMouse,  // straight line, uniform speed, then click
    BezierMouse   // curved path, ease in/out, jitter, irregular timing, random point inside element
}

public enum PwBrowser { Chromium, Firefox }

public sealed record PwOptions(PwBrowser Browser, bool Headless, Input Input, bool Stealth = false);

// General page. Selenium cannot do fast mouse paths 
public interface IBotPage
{
    Task GotoAsync(string url);
    Task<int> CountAsync(string selector);
    Task<(double L, double T, double W, double H)> RectAsync(string selector, int index);
    Task HoverElementAsync(string selector, int index);
    Task ClickElementAsync(string selector, int index);
    Task JsClickAsync(string selector, int index);
    Task MouseMoveAsync(double x, double y);
    Task MouseClickAsync();
    Task WheelAsync(double deltaY);
}

static class Js
{
    // Scrolls the element to the viewport center and returns its viewport rect.
    public const string RectFn =
        "a => { const el = document.querySelectorAll(a.s)[a.i];" +
        " el.scrollIntoView({ block: 'center', behavior: 'instant' });" +
        " const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }";

    public const string RectBody =
        "const el = document.querySelectorAll(arguments[0])[arguments[1]];" +
        " el.scrollIntoView({ block: 'center', behavior: 'instant' });" +
        " const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height];";
}

public sealed class MousePos
{
    public double X;
    public double Y;
}

public static class BotProtocol
{
    // Page contract
    public static async Task RunAsync(IBotPage page, Input input, Random rng)
    {
        if (input == Input.None)
        {
            await Task.Delay(3_000); // JS metrics + at least one heartbeat
            return;
        }

        // Machine-like timing for scripted modes, irregular for human-like.
        var human = input == Input.BezierMouse;
        int Pause() => human ? rng.Next(250, 900) : 300;
        var pos = new MousePos { X = rng.Next(50, 300), Y = rng.Next(50, 300) };

        await Task.Delay(human ? rng.Next(600, 1600) : 500);

        var toc = Math.Min(await page.CountAsync(".toc a"), 5);
        var sections = Math.Min(await page.CountAsync("details > summary"), 5);
        var stars = Math.Min(await page.CountAsync(".star"), 5);

        // Randomised per run, identically for every tier
        var plan = new List<(string Sel, int Idx)>();

        for (var k = rng.Next(0, 3); k > 0 && toc > 0; k--)
            plan.Add((".toc a", rng.Next(toc)));

        plan.AddRange(Enumerable.Range(0, sections)
            .OrderBy(_ => rng.Next())
            .Take(rng.Next(3, 6))
            .Select(i => ("details > summary", i)));

        for (var k = rng.Next(1, 4); k > 0 && stars > 0; k--)
            plan.Add((".star", rng.Next(stars)));

        foreach (var (sel, idx) in plan)
        {
            await ActAsync(page, sel, idx, input, pos, rng);
            await Task.Delay(Pause());
        }

        if (human)
        {
            for (var k = 0; k < 5; k++)
            {
                await page.WheelAsync(rng.Next(80, 220));
                await Task.Delay(rng.Next(80, 300));
            }
        }
        else
        {
            await page.WheelAsync(1_500);
        }

        // Let a heartbeat carry the final counters before the browser is closed.
        await Task.Delay(2_500);
    }

    static async Task ActAsync(IBotPage p, string sel, int idx, Input input, MousePos pos, Random rng)
    {
        switch (input)
        {
            case Input.Hover:
                await p.HoverElementAsync(sel, idx);
                break;

            case Input.ElementClick:
                await p.ClickElementAsync(sel, idx);
                break;

            case Input.JsClick:
                await p.JsClickAsync(sel, idx);
                break;

            case Input.LinearMouse:
            {
                var (l, t, w, h) = await p.RectAsync(sel, idx);
                await LinearMoveAsync(p, pos, l + w / 2, t + h / 2);
                await p.MouseClickAsync();
                break;
            }

            case Input.BezierMouse:
            {
                var (l, t, w, h) = await p.RectAsync(sel, idx);
                var tx = l + w * (0.2 + 0.6 * rng.NextDouble());
                var ty = t + h * (0.2 + 0.6 * rng.NextDouble());
                await BezierMoveAsync(p, pos, tx, ty, rng);
                await Task.Delay(rng.Next(60, 180));
                await p.MouseClickAsync();
                break;
            }
        }
    }

    static async Task LinearMoveAsync(IBotPage p, MousePos pos, double tx, double ty)
    {
        const int steps = 20;
        var (x0, y0) = (pos.X, pos.Y);

        for (var i = 1; i <= steps; i++)
        {
            await p.MouseMoveAsync(x0 + (tx - x0) * i / steps, y0 + (ty - y0) * i / steps);
            await Task.Delay(8); // uniform speed
        }

        pos.X = tx;
        pos.Y = ty;
    }

    static async Task BezierMoveAsync(IBotPage p, MousePos pos, double tx, double ty, Random rng)
    {
        var (x0, y0) = (pos.X, pos.Y);
        var dx = tx - x0;
        var dy = ty - y0;
        var dist = Math.Max(1, Math.Sqrt(dx * dx + dy * dy));

        // Control points are offset perpendicular to the direct line -> curved path.
        var nx = -dy / dist;
        var ny = dx / dist;
        var o1 = (rng.NextDouble() - 0.5) * dist * 0.4;
        var o2 = (rng.NextDouble() - 0.5) * dist * 0.4;
        var (c1x, c1y) = (x0 + dx * 0.3 + nx * o1, y0 + dy * 0.3 + ny * o1);
        var (c2x, c2y) = (x0 + dx * 0.7 + nx * o2, y0 + dy * 0.7 + ny * o2);

        var steps = Math.Clamp((int)(dist / 9), 15, 90);

        for (var i = 1; i <= steps; i++)
        {
            var t = (double)i / steps;
            var e = t * t * t * (t * (6 * t - 15) + 10); // slow-fast-slow
            var u = 1 - e;

            var x = u * u * u * x0 + 3 * u * u * e * c1x + 3 * u * e * e * c2x + e * e * e * tx;
            var y = u * u * u * y0 + 3 * u * u * e * c1y + 3 * u * e * e * c2y + e * e * e * ty;

            await p.MouseMoveAsync(x + (rng.NextDouble() - 0.5) * 1.4, y + (rng.NextDouble() - 0.5) * 1.4);
            await Task.Delay(rng.Next(5, 15)); // irregular event interval
        }

        pos.X = tx;
        pos.Y = ty;
    }
}

sealed class PlaywrightPage : IBotPage
{
    readonly IPage _p;

    public PlaywrightPage(IPage p) => _p = p;

    public async Task GotoAsync(string url) =>
        await _p.GotoAsync(url, new() { WaitUntil = WaitUntilState.Load, Timeout = 30_000 });

    public Task<int> CountAsync(string selector) => _p.Locator(selector).CountAsync();

    public async Task<(double L, double T, double W, double H)> RectAsync(string selector, int index)
    {
        var r = await _p.EvaluateAsync<double[]>(Js.RectFn, new { s = selector, i = index });
        return (r[0], r[1], r[2], r[3]);
    }

    public Task HoverElementAsync(string selector, int index) =>
        _p.Locator(selector).Nth(index).HoverAsync();

    public Task ClickElementAsync(string selector, int index) =>
        _p.Locator(selector).Nth(index).ClickAsync();

    public async Task JsClickAsync(string selector, int index) =>
        await _p.EvaluateAsync("a => document.querySelectorAll(a.s)[a.i].click()", new { s = selector, i = index });

    public Task MouseMoveAsync(double x, double y) => _p.Mouse.MoveAsync((float)x, (float)y);

    public async Task MouseClickAsync()
    {
        await _p.Mouse.DownAsync();
        await Task.Delay(70); // press duration
        await _p.Mouse.UpAsync();
    }

    public Task WheelAsync(double deltaY) => _p.Mouse.WheelAsync(0, (float)deltaY);
}

public static class PlaywrightBot
{
    // Intentionally minimal and documented: a baseline stealth.
    const string StealthJs =
        "Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => undefined });" +
        "window.chrome = window.chrome || { runtime: {} };";

    public static async Task RunAsync(BotRun run, PwOptions o)
    {
        using var pw = await Playwright.CreateAsync();

        var launch = new BrowserTypeLaunchOptions { Headless = o.Headless };
        if (o.Stealth)
            launch.Args = new[] { "--disable-blink-features=AutomationControlled" };

        await using var browser = o.Browser == PwBrowser.Firefox
            ? await pw.Firefox.LaunchAsync(launch)
            : await pw.Chromium.LaunchAsync(launch);

        var contextOptions = new BrowserNewContextOptions { Locale = run.Locale };

        if (o.Stealth)
        {
            // Replace "HeadlessChrome" in the UA (Windows runner).
            var major = browser.Version.Split('.')[0];
            contextOptions.UserAgent =
                $"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) " +
                $"Chrome/{major}.0.0.0 Safari/537.36";
        }

        await using var context = await browser.NewContextAsync(contextOptions);

        if (o.Stealth)
            await context.AddInitScriptAsync(StealthJs);

        var page = new PlaywrightPage(await context.NewPageAsync());

        await page.GotoAsync(run.Url);
        await BotProtocol.RunAsync(page, o.Input, Random.Shared);
    }
}