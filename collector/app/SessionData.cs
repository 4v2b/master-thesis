public class SessionData
{
    // Identity (grouping only, never model features)
    public string SessionId { get; set; } = "";
    public string Label { get; set; } = "unknown";
    public string ClientType { get; set; } = "unknown";
    public string UserId { get; set; } = "NA";

    // Transport
    public string JA4_a { get; set; } = "unknown";
    public string JA4_b { get; set; } = "unknown";
    public string JA4_c { get; set; } = "unknown";
    public int? CipherCount { get; set; }

    // HTTP (raw values from request headers)
    public string? UserAgent { get; set; }
    public bool HasAcceptLang { get; set; }
    public bool HasSecChUa { get; set; }
    public string ServerUaFamily { get; set; } = "unknown";
    public string ServerPlatform { get; set; } = "unknown";
    public string ServerLanguage { get; set; } = "unknown";

    // JS-reported values
    public bool JsExecuted { get; set; }
    public string JsUaFamily { get; set; } = "unknown";
    public string JsPlatformRaw { get; set; } = "unknown";
    public string JsPlatform { get; set; } = "unknown";
    public string JsLanguage { get; set; } = "unknown";
    public bool? JsUaMatch { get; set; }
    public int? ResourceCount { get; set; }
    public bool? WebDriverDetected { get; set; }
    public int? Cores { get; set; }
    public int? OuterInnerDiff { get; set; }

    // Timing
    public DateTime? HtmlTime { get; set; }
    public DateTime? CssTime { get; set; }
    public List<DateTime> Timestamps { get; } = new();

    // Behavior
    public int? MouseMoves { get; set; }
    public int? Clicks { get; set; }
    public int? Scrolls { get; set; }
    public int? KeyDowns { get; set; }
    public int? Touches { get; set; }
    public int? UntrustedEvents { get; set; }
    public int? FirstInteractionMs { get; set; }
    public int? MouseDist { get; set; }
    public double? MouseStraightness { get; set; }
    public double? MouseTimeStd { get; set; }

    // Bookkeeping (not written to CSV)
    public DateTime LastSeen { get; set; }
    public bool IsPersisted { get; set; }
}