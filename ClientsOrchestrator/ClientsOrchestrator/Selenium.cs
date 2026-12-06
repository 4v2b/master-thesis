using OpenQA.Selenium;
using OpenQA.Selenium.Chrome;
using OpenQA.Selenium.Interactions;

namespace ClientsOrchestrator;

public static class SeleniumBot
{
    public static async Task RunAsync(BotRun run, bool headless, Input input)
    {
        if (input is Input.LinearMouse or Input.BezierMouse)
            throw new NotSupportedException("Mouse-path modes need a CDP engine (Playwright/Puppeteer).");

        var options = new ChromeOptions();
        if (headless)
            options.AddArgument("--headless=new");
        options.AddArgument($"--lang={run.Locale}");

        using var driver = new ChromeDriver(options);
        var page = new SeleniumPage(driver);

        await page.GotoAsync(run.Url);
        await BotProtocol.RunAsync(page, input, Random.Shared);
    }
}

sealed class SeleniumPage : IBotPage
{
    readonly ChromeDriver _d;

    public SeleniumPage(ChromeDriver d) => _d = d;

    public async Task GotoAsync(string url) => await _d.Navigate().GoToUrlAsync(url);

    public Task<int> CountAsync(string selector) =>
        Task.FromResult(_d.FindElements(By.CssSelector(selector)).Count);

    public Task<(double L, double T, double W, double H)> RectAsync(string selector, int index)
    {
        var r = (System.Collections.IList)_d.ExecuteScript(Js.RectBody, selector, index);
        return Task.FromResult((
            Convert.ToDouble(r[0]), Convert.ToDouble(r[1]),
            Convert.ToDouble(r[2]), Convert.ToDouble(r[3])));
    }

    // Selenium's default scroll puts the element at the very top o,
    // overlays intercept the click unless centered first.
    IWebElement Find(string selector, int index)
    {
        var el = _d.FindElements(By.CssSelector(selector))[index];
        _d.ExecuteScript("arguments[0].scrollIntoView({ block: 'center', behavior: 'instant' })", el);
        return el;
    }

    public Task HoverElementAsync(string selector, int index)
    {
        new Actions(_d).MoveToElement(Find(selector, index)).Perform();
        return Task.CompletedTask;
    }

    public Task ClickElementAsync(string selector, int index)
    {
        Find(selector, index).Click();
        return Task.CompletedTask;
    }

    public Task JsClickAsync(string selector, int index)
    {
        _d.ExecuteScript("document.querySelectorAll(arguments[0])[arguments[1]].click()", selector, index);
        return Task.CompletedTask;
    }

    public Task MouseMoveAsync(double x, double y) => throw new NotSupportedException();

    public Task MouseClickAsync() => throw new NotSupportedException();

    public Task WheelAsync(double deltaY)
    {
        _d.ExecuteScript("window.scrollBy(0, arguments[0])", deltaY);
        return Task.CompletedTask;
    }
}