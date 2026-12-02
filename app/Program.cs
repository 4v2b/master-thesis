using System.Collections.Concurrent;
using System.Globalization;
using Microsoft.Extensions.Caching.Memory;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddMemoryCache(o => o.ExpirationScanFrequency = TimeSpan.FromSeconds(1));
var app = builder.Build();

var authKey = builder.Configuration.GetValue<string>("AuthKey");
var cache = app.Services.GetRequiredService<IMemoryCache>();
var fileLock = new object();
var allSessions = new ConcurrentDictionary<string, SessionData>();

const string datasetPath = "../dataset.csv";

const string CsvHeader =
    "session_id,label,client_type,user_id," +
    "JA4_a,JA4_b,JA4_c,CipherCount," +
    "UserAgent,HasAcceptLang,HasSecChUa,ServerUaFamily,ServerPlatform,ServerLanguage," +
    "JsExecuted,JsUaFamily,JsPlatformRaw,JsPlatform,JsLanguage,JsUaMatch,HeaderConsistencyScore," +
    "HtmlToCssDeltaMs,IAT_Mean,IAT_Std,ResourceCount,WebDriverDetected,Cores,OuterInnerDiff," +
    "MouseMoves,Clicks,Scrolls,KeyDowns,Touches,UntrustedEvents,FirstInteractionMs," +
    "MouseDist,MouseStraightness,MouseTimeStd\n";

if (!File.Exists(datasetPath))
    File.WriteAllText(datasetPath, CsvHeader);

// ---------------------------------------------------------------- helpers

string Clean(string? v) => string.IsNullOrWhiteSpace(v) ? "" : v.Trim().Trim('"').Trim();
string Csv(string? v) => "\"" + (v ?? "").Replace("\"", "\"\"") + "\"";
string NI(int? v) => v?.ToString(CultureInfo.InvariantCulture) ?? "NA";
string ND(double? v) => v is null || double.IsNaN(v.Value) ? "NA" : v.Value.ToString("0.###", CultureInfo.InvariantCulture);
string NB(bool? v) => v?.ToString() ?? "NA";
string NS(string? v) => string.IsNullOrEmpty(v) || v == "unknown" ? "NA" : v;

// input must be lower-case
string BrowserFromUa(string ua) =>
    ua.Contains("edg") ? "edge" :
    ua.Contains("opr/") ? "opera" :
    ua.Contains("firefox") || ua.Contains("fxios") ? "firefox" :
    ua.Contains("chrome") || ua.Contains("crios") ? "chrome" :
    ua.Contains("safari") ? "safari" : "other";

string OsFromUa(string ua) =>
    ua.Contains("android") ? "android" :
    ua.Contains("iphone") || ua.Contains("ipad") ? "ios" :
    ua.Contains("windows") ? "windows" :
    ua.Contains("mac os") ? "macos" :
    ua.Contains("linux") || ua.Contains("x11") ? "linux" : "other";

string OsFromNavPlatform(string p) =>
    p.StartsWith("win") ? "windows" :
    p.StartsWith("mac") ? "macos" :
    p.StartsWith("iphone") || p.StartsWith("ipad") ? "ios" :
    p.Contains("android") ? "android" :
    p.StartsWith("linux") ? "linux" : "other";

// ---------------------------------------------------------------- persistence

void WriteSessionOnce(SessionData s)
{
    lock (s)
    {
        if (s.IsPersisted)
            return;

        double? deltaMs = null;
        if (s.HtmlTime.HasValue && s.CssTime.HasValue)
            deltaMs = (s.CssTime.Value - s.HtmlTime.Value).TotalMilliseconds;

        // Legacy summary score;
        int? hcs = null;
        if (s.JsExecuted)
        {
            hcs = 0;
            if (s.ServerUaFamily != "unknown" && s.JsUaFamily == s.ServerUaFamily) hcs++;
            if (s.ServerPlatform != "unknown" && s.JsPlatform == s.ServerPlatform) hcs++;
            if (s.ServerLanguage != "unknown" && s.JsLanguage == s.ServerLanguage) hcs++;
        }

        double? iatMean = null, iatStd = null;
        var ts = s.Timestamps.OrderBy(t => t).ToArray();
        if (ts.Length > 1)
        {
            var iats = new double[ts.Length - 1];
            for (int i = 1; i < ts.Length; i++)
                iats[i - 1] = (ts[i] - ts[i - 1]).TotalMilliseconds;

            var mean = iats.Average();
            iatMean = mean;
            iatStd = iats.Length > 1
                ? Math.Sqrt(iats.Sum(x => Math.Pow(x - mean, 2)) / (iats.Length - 1))
                : 0;
        }

        string Js(string v) => s.JsExecuted ? NS(v) : "NA";

        var row = string.Join(",", new[]
        {
            Csv(s.SessionId), Csv(s.Label), Csv(s.ClientType), Csv(s.UserId),
            Csv(NS(s.JA4_a)), Csv(NS(s.JA4_b)), Csv(NS(s.JA4_c)), Csv(NI(s.CipherCount)),
            Csv(s.UserAgent ?? "NA"), Csv(s.HasAcceptLang.ToString()), Csv(s.HasSecChUa.ToString()),
            Csv(NS(s.ServerUaFamily)), Csv(NS(s.ServerPlatform)), Csv(NS(s.ServerLanguage)),
            Csv(s.JsExecuted.ToString()), Csv(Js(s.JsUaFamily)), Csv(Js(s.JsPlatformRaw)),
            Csv(Js(s.JsPlatform)), Csv(Js(s.JsLanguage)), Csv(NB(s.JsUaMatch)), Csv(NI(hcs)),
            Csv(ND(deltaMs)), Csv(ND(iatMean)), Csv(ND(iatStd)), Csv(NI(s.ResourceCount)),
            Csv(NB(s.WebDriverDetected)), Csv(NI(s.Cores)), Csv(NI(s.OuterInnerDiff)),
            Csv(NI(s.MouseMoves)), Csv(NI(s.Clicks)), Csv(NI(s.Scrolls)), Csv(NI(s.KeyDowns)),
            Csv(NI(s.Touches)), Csv(NI(s.UntrustedEvents)), Csv(NI(s.FirstInteractionMs)),
            Csv(NI(s.MouseDist)), Csv(ND(s.MouseStraightness)), Csv(ND(s.MouseTimeStd))
        }) + "\n";

        lock (fileLock)
        {
            File.AppendAllText(datasetPath, row);
        }

        s.IsPersisted = true;
    }
}

// a session is closed after 5 s without requests.
var sweeper = new Timer(_ =>
{
    var cutoff = DateTime.UtcNow.AddSeconds(-5);

    foreach (var s in allSessions.Values)
    {
        if (s.IsPersisted || s.LastSeen >= cutoff)
            continue;

        try { WriteSessionOnce(s); }
        catch (Exception ex) { app.Logger.LogError(ex, "Persist failed for {Id}", s.SessionId); }
    }
}, null, TimeSpan.FromSeconds(1), TimeSpan.FromSeconds(1));

// ---------------------------------------------------------------- middleware

// Link-preview crawlers fetch any URL pasted into a chat and must never become sessions.
string[] PreviewAgents =
{
    "telegrambot", "discordbot", "whatsapp", "slackbot", "facebookexternalhit", "facebot",
    "twitterbot", "linkedinbot", "skypeuripreview", "googlebot", "bingbot", "applebot"
};

// No caching: otherwise humans get CSS from cache and bots don't (label leak).
app.Use(async (context, next) =>
{
    context.Response.Headers.CacheControl = "no-store";
    await next();
});

app.Use(async (context, next) =>
{
    var path = context.Request.Path.Value ?? "";

    if (path is "/export-dataset" or "/clear-dataset")
    {
        await next();
        return;
    }

    // HEAD/OPTIONS probes must not create or extend sessions.
    if (!HttpMethods.IsGet(context.Request.Method))
    {
        await next();
        return;
    }

    var q = context.Request.Query;
    var headers = context.Request.Headers;
    var now = DateTime.UtcNow;
    var label = Clean(q["label"].FirstOrDefault());

    string sessionId;
    string uid = "NA";

    if (path == "/")
    {
        // A new session is created only on the main page and only with a label.
        if (label == "")
        {
            await next();
            return;
        }

        // Link previewers (Telegram, Discord, ...) never become sessions.
        var previewUa = (headers["User-Agent"].FirstOrDefault() ?? "").ToLowerInvariant();
        if (PreviewAgents.Any(p => previewUa.Contains(p)))
        {
            await next();
            return;
        }

        // Humans must press "start" on the gate page first (crawlers never click).
        if (label == "human" && !q.ContainsKey("start"))
        {
            await next();
            return;
        }

        sessionId = Clean(q["session_id"].FirstOrDefault());
        if (sessionId == "")
            sessionId = Guid.NewGuid().ToString("N")[..12];

        if (label == "human")
        {
            uid = context.Request.Cookies["research_uid"] ?? Guid.NewGuid().ToString("N")[..8];
            context.Response.Cookies.Append("research_uid", uid, new CookieOptions
            {
                HttpOnly = true,
                SameSite = SameSiteMode.Lax,
                Path = "/",
                MaxAge = TimeSpan.FromDays(30)
            });
        }

        context.Response.Cookies.Append("research_session_id", sessionId, new CookieOptions
        {
            HttpOnly = true,
            SameSite = SameSiteMode.Lax,
            Path = "/"
        });
    }
    else
    {
        // Other requests only append to an existing session (cookie, or ?session_id= for bots).
        sessionId = context.Request.Cookies["research_session_id"]
                    ?? Clean(q["session_id"].FirstOrDefault());

        if (sessionId == "" || !cache.TryGetValue(sessionId, out _))
        {
            await next();
            return;
        }
    }

    context.Items["sid"] = sessionId;
    var isClientMetrics = path == "/client-metrics";

    var clientType = Clean(q["client_type"].FirstOrDefault());
    if (clientType == "")
        clientType = "unknown";

    var session = cache.GetOrCreate(sessionId, entry =>
    {
        entry.SlidingExpiration = TimeSpan.FromSeconds(60);

        // Fallback only: WriteSessionOnce is idempotent.
        entry.RegisterPostEvictionCallback((key, value, reason, state) =>
        {
            if (value is not SessionData sd)
                return;

            try { WriteSessionOnce(sd); }
            catch (Exception ex)
            {
                app.Logger.LogError(ex, "Failed to persist session {SessionId} ({Reason})", sd.SessionId, reason);
            }
        });

        var created = new SessionData
        {
            SessionId = sessionId,
            ClientType = clientType,
            UserId = uid,
            LastSeen = now
        };

        allSessions[sessionId] = created;
        return created;
    })!;

    lock (session)
    {
        session.LastSeen = now;

        if (!isClientMetrics)
            session.Timestamps.Add(now);

        // ---- Transport
        var ja4 = headers["X-JA4-Fingerprint"].FirstOrDefault();

        if (!string.IsNullOrEmpty(ja4) && ja4 != "unknown" && session.JA4_a == "unknown")
        {
            var parts = ja4.Split('_');
            session.JA4_a = parts[0];
            if (parts.Length > 1) session.JA4_b = parts[1];
            if (parts.Length > 2) session.JA4_c = parts[2];

            if (parts[0].Length >= 6 && int.TryParse(parts[0].Substring(4, 2), out var cc))
                session.CipherCount = cc;
        }

        // ---- HTTP (raw values, consistency features are computed offline)
        session.HasAcceptLang |= headers.ContainsKey("Accept-Language");
        session.HasSecChUa |= headers.ContainsKey("Sec-CH-UA");

        var rawUa = headers["User-Agent"].FirstOrDefault();
        if (session.UserAgent is null && !string.IsNullOrEmpty(rawUa))
        {
            session.UserAgent = rawUa;
            var lower = rawUa.ToLowerInvariant();
            session.ServerUaFamily = BrowserFromUa(lower);
            session.ServerPlatform = OsFromUa(lower);
        }

        var acceptLang = headers["Accept-Language"].FirstOrDefault();
        if (session.ServerLanguage == "unknown" && !string.IsNullOrEmpty(acceptLang))
            session.ServerLanguage = acceptLang.Split(',')[0].Split('-')[0].Trim().ToLowerInvariant();

        // ---- Label / client type
        if (label != "")
            session.Label = label;

        if (session.Label == "human" && session.ClientType == "unknown" && session.UserAgent is not null)
        {
            var lower = session.UserAgent.ToLowerInvariant();
            session.ClientType = $"human-{BrowserFromUa(lower)}-{OsFromUa(lower)}";
        }

        // ---- Rendering timing
        if (path == "/")
            session.HtmlTime ??= now;
        else if (path == "/assets/style.css")
            session.CssTime ??= now;
    }

    await next();
});

// ---------------------------------------------------------------- dataset endpoints

app.MapGet("/export-dataset", (HttpContext context) =>
{
    if (context.Request.Headers["Authorization"].ToString() != $"Bearer {authKey}")
        return Results.Unauthorized();

    if (!File.Exists(datasetPath))
        return Results.NotFound();

    var cutoff = DateTime.UtcNow.AddSeconds(-6);
    foreach (var s in allSessions.Values)
    {
        if (s.LastSeen < cutoff)
            WriteSessionOnce(s);
    }

    byte[] bytes;
    lock (fileLock)
    {
        bytes = File.ReadAllBytes(datasetPath);
    }

    return Results.File(bytes, "text/csv", "dataset.csv");
});

app.MapGet("/clear-dataset", (HttpContext context) =>
{
    if (context.Request.Headers["Authorization"].ToString() != $"Bearer {authKey}")
        return Results.Unauthorized();

    // Live sessions must not be written into the fresh file.
    foreach (var s in allSessions.Values)
    {
        lock (s) { s.IsPersisted = true; }
    }
    allSessions.Clear();

    lock (fileLock)
    {
        File.WriteAllText(datasetPath, CsvHeader);
    }

    return Results.Ok();
});

// ---------------------------------------------------------------- site

// Page texts, placeholders @@key@@ are replaced
// language does not touch any collected feature.
var Texts = new Dictionary<string, Dictionary<string, string>>
{
    ["en"] = new()
    {
        ["gate_title"] = "Automated traffic study",
        
        ["gate_p1"] = "This study collects technical data about your browser, connection, and interactions with the page, including mouse movements, clicks, scrolling, and keyboard events. Raw mouse coordinates are processed in your browser and are not sent individually. The data may be linked to a session or browser and cannot be guaranteed to be anonymous.",
        ["gate_p3"] = "The data will be used solely for this study and retained for as long as necessary to analyze and evaluate its results. Participation is voluntary. For questions about your data, contact: vitalijber2004@gmail.com.",
        ["gate_p2"] = "After pressing the button, feel free to read the short article and try its interactive elements for about 20-30 seconds.",
        ["gate_btn"] = "I agree, start",
        ["title"] = "The Venus flytrap",
        ["muted"] = "Research page: only anonymous technical request data is collected.",
        ["lead"] = "A small carnivorous plant whose leaves snap shut in a fraction of a second.",
        ["fig1"] = "An open trap",
        ["fig2"] = "A closed trap",
        ["fig3"] = "A plant in a pot",
        ["fig_hint"] = "Click a picture to enlarge it.",
        ["p1"] = "The Venus flytrap (Dionaea muscipula) grows naturally in the wetlands of North and South Carolina. Its traps are modified leaves lined with tiny trigger hairs. Open the sections below to learn more.",
        ["faq_title"] = "Quick facts",
        ["s1_title"] = "How does the trap work?",
        ["s1_body"] = "Each trap has trigger hairs on its inner surface. Two touches within about twenty seconds make the lobes snap shut, which keeps the plant from reacting to raindrops.",
        ["s2_title"] = "What does it eat?",
        ["s2_body"] = "Mostly insects and spiders. Once the trap closes tightly, digestion takes about a week or more, and then the trap reopens. Each trap can catch only a few meals before it turns black and dies.",
        ["s3_title"] = "Where does it grow?",
        ["s3_body"] = "In nutrient-poor, acidic, boggy soil with plenty of sun. Its natural range is small, and habitat loss and poaching threaten wild populations.",
        ["s4_title"] = "How to care for it?",
        ["s4_body"] = "Give it bright light, keep the soil wet, and water with distilled or rain water. Avoid fertilizer, and do not trigger the traps for fun.",
        ["s5_title"] = "Does it sleep in winter?",
        ["s5_body"] = "Yes. It needs a cool dormant period of a few months, during which growth slows and the traps stay small.",
        ["toc_title"] = "In this article",
        ["rate_title"] = "Rate this article",
        ["rate_thanks"] = "Thank you! Your rating: {0}/5",
        ["outro"] = "Thank you for reading. You can keep exploring the page as long as you like."
    },
    ["uk"] = new()
    {
        ["gate_title"] = "Дослідження автоматизованого трафіку",
        ["gate_p1"] = "Дослідження збирає технічні дані про браузер, з'єднання та взаємодію зі сторінкою, зокрема рухи миші, кліки, прокручування й події клавіатури. Сирі координати миші обробляються у браузері та окремо не надсилаються. Дані можуть бути пов'язані із сесією або браузером і не гарантовано є анонімними.",
        ["gate_p3"] = "Дані використовуватимуться лише для цього дослідження та зберігатимуться протягом періоду, необхідного для аналізу й оцінювання його результатів. Участь добровільна. Із запитаннями щодо даних звертайтеся: vitalijber2004@gmail.com.",
        ["gate_p2"] = "Після натискання кнопки можете прочитати коротку статтю й спробувати її інтерактивні елементи приблизно 20-30 секунд.",
        ["gate_btn"] = "Погоджуюсь, почати",
        ["title"] = "Венерина мухоловка",
        ["muted"] = "Дослідницька сторінка: збираються лише анонімні технічні дані запитів.",
        ["lead"] = "Невелика хижа рослина, листки якої зачиняються за частку секунди.",
        ["fig1"] = "Відкрита пастка",
        ["fig2"] = "Закрита пастка",
        ["fig3"] = "Рослина у горщику",
        ["fig_hint"] = "Натисніть на малюнок, щоб збільшити його.",
        ["p1"] = "Венерина мухоловка (Dionaea muscipula) природно росте на болотах Північної та Південної Кароліни. Її пастки це видозмінені листки з чутливими волосками. Розгорніть розділи нижче, щоб дізнатися більше.",
        ["faq_title"] = "Коротко про рослину",
        ["s1_title"] = "Як працює пастка?",
        ["s1_body"] = "На внутрішній поверхні пастки є чутливі волоски. Два дотики приблизно за двадцять секунд змушують стулки зачинитися, тож рослина не реагує на краплі дощу.",
        ["s2_title"] = "Чим вона живиться?",
        ["s2_body"] = "Переважно комахами та павуками. Коли пастка щільно зачиняється, травлення триває близько тижня або довше, після чого вона знову відкривається. Кожна пастка спрацьовує лише кілька разів, а потім чорніє й відмирає.",
        ["s3_title"] = "Де вона росте?",
        ["s3_body"] = "На бідних кислих болотистих ґрунтах із великою кількістю сонця. Природний ареал невеликий, а втрата середовища й браконьєрство загрожують дикій популяції.",
        ["s4_title"] = "Як за нею доглядати?",
        ["s4_body"] = "Забезпечте яскраве світло, тримайте ґрунт вологим і поливайте дистильованою або дощовою водою. Не використовуйте добрива й не дратуйте пастки заради розваги.",
        ["s5_title"] = "Чи спить вона взимку?",
        ["s5_body"] = "Так. Їй потрібен прохолодний період спокою тривалістю кілька місяців, коли ріст сповільнюється, а пастки лишаються дрібними.",
        ["toc_title"] = "У цій статті",
        ["rate_title"] = "Оцініть статтю",
        ["rate_thanks"] = "Дякуємо! Ваша оцінка: {0}/5",
        ["outro"] = "Дякуємо за читання. Можете й далі досліджувати сторінку, скільки завгодно."
    }
};

// ?lang=uk|en flag; otherwise the first Accept-Language entry decides.
string PickLang(HttpContext ctx)
{
    var l = Clean(ctx.Request.Query["lang"].FirstOrDefault()).ToLowerInvariant();
    if (l is "uk" or "en")
        return l;

    var first = (ctx.Request.Headers["Accept-Language"].FirstOrDefault() ?? "")
        .Split(',')[0].Trim().ToLowerInvariant();

    return first.StartsWith("uk") ? "uk" : "en";
}

string Render(string template, string lang)
{
    var html = template.Replace("@@lang@@", lang);
    foreach (var kv in Texts[lang])
        html = html.Replace("@@" + kv.Key + "@@", kv.Value);
    return html;
}

const string GatePage =
    """
    <!DOCTYPE html>
    <html lang="@@lang@@">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Research Gate</title>
    </head>
    <body style="font-family: sans-serif; margin: 40px; max-width: 560px;">
        <p><a href="/?label=human&lang=en">English</a> | <a href="/?label=human&lang=uk">Українська</a></p>
        <h1>@@gate_title@@</h1>
        <p style="font-size:13px;line-height:1.5">@@gate_p1@@</p>
        <p style="font-size:13px;line-height:1.5">@@gate_p2@@</p>
        <p style="font-size:12px;line-height:1.5;color:#9ca3af">@@gate_p3@@</p>
        <button style="
            padding:10px 16px;
            margin-top:14px;
            border:0;
            border-radius:6px;
            background:#2563eb;
            color:#fff;
            font-size:14px;
            font-weight:500;
            cursor:pointer;
        "
        onmouseover="this.style.background='#1d4ed8'"
        onmouseout="this.style.background='#2563eb'"
            onclick="location.href='/?label=human&start=1&lang=@@lang@@'">@@gate_btn@@</button>
    </body>
    </html>
    """;

const string MainPage =
    """
    <!DOCTYPE html>
    <html lang="@@lang@@">
    <head>
        <meta charset="utf-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <link rel="stylesheet" href="/assets/style.css">
        <title>@@title@@</title>
    </head>
    <body>
        <div id="progress"></div>
        <main>
            <p class="muted">@@muted@@</p>
            <h1>@@title@@</h1>
            <p class="lead">@@lead@@</p>

            <nav class="toc" aria-label="@@toc_title@@">
                <strong>@@toc_title@@</strong>
                <ol>
                    <li><a href="#sec1">@@s1_title@@</a></li>
                    <li><a href="#sec2">@@s2_title@@</a></li>
                    <li><a href="#sec3">@@s3_title@@</a></li>
                    <li><a href="#sec4">@@s4_title@@</a></li>
                    <li><a href="#sec5">@@s5_title@@</a></li>
                </ol>
            </nav>

            <div class="gallery">
                <figure><img src="/assets/fig1" alt="@@fig1@@"><figcaption>@@fig1@@</figcaption></figure>
                <figure><img src="/assets/fig2" alt="@@fig2@@"><figcaption>@@fig2@@</figcaption></figure>
                <figure><img src="/assets/fig3" alt="@@fig3@@"><figcaption>@@fig3@@</figcaption></figure>
            </div>
            <p class="muted">@@fig_hint@@</p>

            <p>@@p1@@</p>

            <h2>@@faq_title@@</h2>
            <div class="faq">
                <details id="sec1"><summary>@@s1_title@@</summary><p>@@s1_body@@</p></details>
                <details id="sec2"><summary>@@s2_title@@</summary><p>@@s2_body@@</p></details>
                <details id="sec3"><summary>@@s3_title@@</summary><p>@@s3_body@@</p></details>
                <details id="sec4"><summary>@@s4_title@@</summary><p>@@s4_body@@</p></details>
                <details id="sec5"><summary>@@s5_title@@</summary><p>@@s5_body@@</p></details>
            </div>

            <h2>@@rate_title@@</h2>
            <div id="rating" class="rating" data-thanks="@@rate_thanks@@">
                <button type="button" class="star" data-v="1" aria-label="1">★</button>
                <button type="button" class="star" data-v="2" aria-label="2">★</button>
                <button type="button" class="star" data-v="3" aria-label="3">★</button>
                <button type="button" class="star" data-v="4" aria-label="4">★</button>
                <button type="button" class="star" data-v="5" aria-label="5">★</button>
            </div>
            <p id="rating-msg"></p>

            <p class="muted">@@outro@@</p>
        </main>
        <script src="/assets/app.js"></script>
        <script>
            const m = { mouse: 0, click: 0, scroll: 0, key: 0, touch: 0, untrusted: 0, first: -1 };
            const pts = []; // first 300 mouse points
            const mark = () => { if (m.first < 0) m.first = Math.round(performance.now()); };

            function track(type, key) {
                addEventListener(type, e => {
                    if (!e.isTrusted) { m.untrusted++; return; }
                    m[key]++;
                    mark();
                    if (type === "mousemove" && pts.length < 1000) {
                        const last = pts[pts.length - 1];
                        if (!last || last[0] !== e.clientX || last[1] !== e.clientY)
                            pts.push([e.clientX, e.clientY, performance.now()]);
                    }
                }, { passive: true });
            }
            track("mousemove", "mouse");
            track("click", "click");
            track("scroll", "scroll");
            track("keydown", "key");
            track("touchstart", "touch");

            // A pause longer than this ends a stroke (one continuous movement).
            const STROKE_GAP_MS = 120;
            const median = a => {
                const b = [...a].sort((x, y) => x - y);
                const h = b.length >> 1;
                return b.length % 2 ? b[h] : (b[h - 1] + b[h]) / 2;
            };

            // Per-stroke statistics. Straightness over the whole session would measure how the
            // pointer zigzags between targets, not how a single movement is shaped.
            function moveStats() {
                const strokes = [];
                let cur = [];
                for (const p of pts) {
                    if (cur.length && p[2] - cur[cur.length - 1][2] > STROKE_GAP_MS) {
                        strokes.push(cur);
                        cur = [];
                    }
                    cur.push(p);
                }
                if (cur.length) strokes.push(cur);

                let total = 0;
                const ratios = [];
                const dts = [];

                for (const s of strokes) {
                    let path = 0;
                    for (let i = 1; i < s.length; i++) {
                        path += Math.hypot(s[i][0] - s[i - 1][0], s[i][1] - s[i - 1][1]);
                        dts.push(s[i][2] - s[i - 1][2]);
                    }
                    total += path;

                    if (s.length >= 5 && path >= 30) {
                        const net = Math.hypot(s[s.length - 1][0] - s[0][0], s[s.length - 1][1] - s[0][1]);
                        ratios.push(net / path);
                    }
                }

                let tstd = -1;
                if (dts.length >= 2) {
                    const mean = dts.reduce((a, b) => a + b, 0) / dts.length;
                    tstd = Math.sqrt(dts.reduce((a, b) => a + (b - mean) ** 2, 0) / dts.length);
                }

                return {
                    dist: Math.round(total),
                    straight: ratios.length ? +median(ratios).toFixed(3) : -1,
                    tstd: Math.round(tstd)
                };
            }

            function sendMetrics() {
                const res = performance.getEntriesByType("resource")
                    .filter(r => r.initiatorType !== "fetch");
                const ms = moveStats();

                const p = new URLSearchParams({
                    resource_count: res.length,
                    webdriver: navigator.webdriver === true,
                    cores: navigator.hardwareConcurrency || 0,
                    outer_diff: Math.round(window.outerHeight - window.innerHeight),
                    js_ua: navigator.userAgent,
                    js_platform: navigator.platform || "",
                    js_language: navigator.language || "",
                    mouse: m.mouse, click: m.click, scroll: m.scroll, key: m.key, touch: m.touch,
                    untrusted: m.untrusted, 
                    first_ms: m.first >= 0 ? m.first : null,
                    mouse_dist: ms.dist, 
                    mouse_straight: ms.straight >= 0 ? ms.straight : null, 
                    mouse_tstd: ms.tstd >= 0 ? ms.tstd : null
                });

                fetch("/client-metrics?" + p, { keepalive: true }).catch(() => {});
            }

            addEventListener("load", () => {
                sendMetrics();
                let n = 0;
                const t = setInterval(() => { sendMetrics(); if (++n >= 15) clearInterval(t); }, 2000);
            });
            addEventListener("pagehide", sendMetrics);
        </script>
    </body>
    </html>
    """;

app.MapGet("/", (HttpContext context) =>
{
    var q = context.Request.Query;
    var lang = PickLang(context);

    if (Clean(q["label"].FirstOrDefault()) == "human" && !q.ContainsKey("start"))
        return Results.Content(Render(GatePage, lang), "text/html");

    return Results.Content(Render(MainPage, lang), "text/html");
});

// Put your own pictures into ./images/fig1.jpg, fig2.jpg, fig3.jpg (ideally 960x640, <= 150 KB each).
// The same file is used for the page and for the zoom (no lazy loading, no srcset, no CDN, no extra request).
// A missing file falls back to a small SVG placeholder, so the page works without any images.
const string Fig1Svg =
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 240 160'>" +
    "<rect width='240' height='160' fill='#eaf4ea'/>" +
    "<path d='M120 145 C60 140 35 80 55 25 C95 55 115 95 120 145Z' fill='#2e7d32'/>" +
    "<path d='M120 145 C180 140 205 80 185 25 C145 55 125 95 120 145Z' fill='#2e7d32'/>" +
    "<path d='M118 130 C75 122 55 80 62 45 C92 68 108 98 118 130Z' fill='#c2412d'/>" +
    "<path d='M122 130 C165 122 185 80 178 45 C148 68 132 98 122 130Z' fill='#c2412d'/>" +
    "</svg>";

const string Fig2Svg =
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 240 160'>" +
    "<rect width='240' height='160' fill='#eaf4ea'/>" +
    "<path d='M120 20 C170 50 170 110 120 145 C70 110 70 50 120 20Z' fill='#2e7d32'/>" +
    "<path d='M120 20 L120 145' stroke='#1b5e20' stroke-width='3'/>" +
    "<g stroke='#1b5e20' stroke-width='2'>" +
    "<path d='M98 55 L112 58 M96 80 L112 82 M99 105 L113 105'/>" +
    "<path d='M142 55 L128 58 M144 80 L128 82 M141 105 L127 105'/>" +
    "</g></svg>";

const string Fig3Svg =
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 240 160'>" +
    "<rect width='240' height='160' fill='#eaf4ea'/>" +
    "<path d='M85 100 H155 L148 145 H92 Z' fill='#b5651d'/>" +
    "<path d='M120 100 C100 70 95 50 100 28 C115 50 122 75 120 100Z' fill='#2e7d32'/>" +
    "<path d='M120 100 C140 70 145 50 140 28 C125 50 118 75 120 100Z' fill='#2e7d32'/>" +
    "<path d='M120 100 C112 80 112 62 120 45 C128 62 128 80 120 100Z' fill='#c2412d'/>" +
    "</svg>";

IResult Figure(string name, string placeholderSvg)
{
    var path = Path.Combine(app.Environment.ContentRootPath, "images", name + ".jpg");

    return File.Exists(path)
        ? Results.Bytes(File.ReadAllBytes(path), "image/jpeg")
        : Results.Content(placeholderSvg, "image/svg+xml");
}

app.MapGet("/assets/fig1", () => Figure("fig1", Fig1Svg));
app.MapGet("/assets/fig2", () => Figure("fig2", Fig2Svg));
app.MapGet("/assets/fig3", () => Figure("fig3", Fig3Svg));

app.MapGet("/assets/style.css", () =>
    Results.Content(
        """
        body { font-family: system-ui, sans-serif; margin: 0; line-height: 1.55; color: #1d2b1d; background: #fff; }
        #progress { position: fixed; top: 0; left: 0; height: 4px; width: 0; background: #2e7d32; z-index: 10; pointer-events: none; }
        main { max-width: 720px; margin: 0 auto; padding: 24px 20px 80px; min-height: 130vh; }
        h1 { margin: 8px 0 4px; }
        .lead { font-size: 1.15rem; color: #3b4f3b; }
        .muted { color: #888; font-size: 13px; margin: 4px 0; }
        .toc { background: #f3f8f3; border: 1px solid #d5e5d5; border-radius: 10px; padding: 10px 16px; margin: 16px 0; }
        .toc ol { margin: 6px 0 0; padding-left: 20px; }
        .toc a { color: #2e7d32; text-decoration: none; }
        .toc a:hover { text-decoration: underline; }
        .gallery { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 20px 0 4px; }
        figure { margin: 0; cursor: zoom-in; }
        figure img { width: 100%; aspect-ratio: 3 / 2; object-fit: cover; display: block; border-radius: 10px; transition: transform .15s; }
        figure:hover img { transform: scale(1.03); }
        figcaption { font-size: 13px; color: #666; margin-top: 4px; }
        figure.zoom { grid-column: 1 / -1; cursor: zoom-out; }
        details { border: 1px solid #cfe0cf; border-radius: 10px; padding: 0 14px; margin: 10px 0; background: #f7fbf7; scroll-margin-top: 12px; }
        summary { cursor: pointer; padding: 12px 0; font-weight: 600; }
        summary, .star, .toc a { scroll-margin-top: 24px; }
        details[open] summary { color: #2e7d32; }
        .rating { display: flex; gap: 6px; margin: 8px 0; }
        .star { font-size: 28px; line-height: 1; padding: 4px 8px; color: #c9c9c9; background: #fff; border: 1px solid #ddd; border-radius: 8px; cursor: pointer; transition: transform .15s; }
        .star:hover { transform: scale(1.15); }
        .star.on { color: #f2b01e; border-color: #f2b01e; }
        @media (max-width: 520px) {
            .gallery { grid-template-columns: 1fr; }
        }
        """,
        "text/css"));

app.MapGet("/assets/app.js", () =>
    Results.Content(
        """
        fetch('/assets/data1');
        setTimeout(() => { fetch('/assets/data2'); }, 40);
        setTimeout(() => { fetch('/assets/data3'); }, 90);
        setTimeout(() => { fetch('/assets/data4'); }, 170);

        // Everything below is client-side only: interactions must never cause server requests,
        // otherwise request timing would differ between users who interact and those who do not.

        // Table of contents: open the target section, then the browser jumps to the anchor.
        document.querySelectorAll(".toc a").forEach(a => {
            a.addEventListener("click", () => {
                const target = document.querySelector(a.getAttribute("href"));
                if (target) target.open = true;
            });
        });

        // Star rating.
        const rating = document.getElementById("rating");
        const ratingMsg = document.getElementById("rating-msg");
        rating.querySelectorAll(".star").forEach(star => {
            star.onclick = () => {
                const v = +star.dataset.v;
                rating.querySelectorAll(".star").forEach(s => s.classList.toggle("on", +s.dataset.v <= v));
                ratingMsg.textContent = rating.dataset.thanks.replace("{0}", v);
            };
        });

        // Click on a picture: enlarge in place (same file, no new request).
        document.querySelectorAll(".gallery figure").forEach(f => {
            f.onclick = () => f.classList.toggle("zoom");
        });

        // Reading progress bar.
        const bar = document.getElementById("progress");
        addEventListener("scroll", () => {
            const max = document.documentElement.scrollHeight - innerHeight;
            bar.style.width = (max > 0 ? (scrollY / max) * 100 : 0) + "%";
        }, { passive: true });
        """,
        "application/javascript"));

app.MapGet("/assets/data1", () => Results.Bytes(new byte[5_000], "application/octet-stream"));
app.MapGet("/assets/data2", () => Results.Bytes(new byte[15_000], "application/octet-stream"));
app.MapGet("/assets/data3", () => Results.Bytes(new byte[25_000], "application/octet-stream"));
app.MapGet("/assets/data4", () => Results.Bytes(new byte[35_000], "application/octet-stream"));

app.MapGet("/client-metrics", (HttpContext context) =>
{
    if (context.Items["sid"] is not string sid ||
        !cache.TryGetValue(sid, out SessionData? s) || s is null)
        return Results.NotFound();

    var q = context.Request.Query;

    int? I(string k) =>
        int.TryParse(q[k].FirstOrDefault(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var v) ? v : null;

    double? D(string k) =>
        double.TryParse(q[k].FirstOrDefault(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : null;

    lock (s)
    {
        s.JsExecuted = true;

        // First heartbeat only: later ones would also count our own requests.
        s.ResourceCount ??= I("resource_count");

        if (bool.TryParse(q["webdriver"].FirstOrDefault(), out var wd))
            s.WebDriverDetected = (s.WebDriverDetected ?? false) || wd;

        s.Cores = I("cores");
        s.OuterInnerDiff = I("outer_diff");

        var jsUa = q["js_ua"].FirstOrDefault() ?? "";
        s.JsUaFamily = BrowserFromUa(jsUa.ToLowerInvariant());
        s.JsUaMatch = s.UserAgent is null
            ? null
            : string.Equals(jsUa, s.UserAgent, StringComparison.Ordinal);

        s.JsPlatformRaw = q["js_platform"].FirstOrDefault() ?? "";
        s.JsPlatform = OsFromNavPlatform(s.JsPlatformRaw.ToLowerInvariant());

        var lang = (q["js_language"].FirstOrDefault() ?? "").Split('-')[0].ToLowerInvariant();
        s.JsLanguage = lang == "" ? "unknown" : lang;

        s.MouseMoves = I("mouse");
        s.Clicks = I("click");
        s.Scrolls = I("scroll");
        s.KeyDowns = I("key");
        s.Touches = I("touch");
        s.UntrustedEvents = I("untrusted");
        s.FirstInteractionMs = I("first_ms");
        s.MouseDist = I("mouse_dist");
        s.MouseStraightness = D("mouse_straight");
        s.MouseTimeStd = D("mouse_tstd");
    }

    return Results.Ok();
});

app.Run("http://127.0.0.1:5000");

GC.KeepAlive(sweeper);