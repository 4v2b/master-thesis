"""Shared definitions for the analysis"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

CLEAN = Path("data/clean/dataset_clean.csv")
TAB = Path("data/clean/tables")
FIG = Path("data/clean/fig")

LAYERS: dict[str, list[str]] = {
    "Transport": ["JA4_a", "JA4_b", "JA4_c", "CipherCount"],
    "HTTP": ["UserAgent", "HasAcceptLang", "HasSecChUa", "ServerUaFamily", "ServerPlatform", "ServerLanguage"],
    "Browser/JS": [
        "JsExecuted", "JsUaFamily", "JsPlatformRaw", "JsPlatform", "JsLanguage",
        "ResourceCount", "WebDriverDetected", "Cores", "OuterInnerDiff",
    ],
    "Behaviour": [
        "MouseMoves", "Clicks", "Scrolls", "KeyDowns", "Touches", "UntrustedEvents",
        "FirstInteractionMs", "MouseDist", "MouseStraightness", "MouseTimeStd",
    ],
    "Timing": ["HtmlToCssDeltaMs", "IAT_Mean", "IAT_Std"],

    "Cross-layer": ["HeaderConsistencyScore", "JsUaMatch"],
}
FEATURES = [c for cols in LAYERS.values() for c in cols]
META = ["session_id", "label", "client_type", "user_id", "_row", "family", "tier", "group", "device", "is_bot"]

BOOL_COLS = ["HasAcceptLang", "HasSecChUa", "JsExecuted", "JsUaMatch", "WebDriverDetected"]
NUMERIC_COLS = [
    "CipherCount", "HeaderConsistencyScore", "HtmlToCssDeltaMs", "IAT_Mean", "IAT_Std", "ResourceCount",
    "Cores", "OuterInnerDiff", "MouseMoves", "Clicks", "Scrolls", "KeyDowns", "Touches",
    "UntrustedEvents", "FirstInteractionMs", "MouseDist", "MouseStraightness", "MouseTimeStd",
]

# NA - JS ran but no mouse/interaction event
# (they are also NA when JS did not run at all; JsExecuted tells the two cases apart).
EVENT_NA_COLS = ["FirstInteractionMs", "MouseStraightness", "MouseTimeStd"]
TIER_ORDER = ["Human", "Http", "SpoofedHttp", "BrowserIdle", "BrowserScripted", "BrowserHumanlike"]
TIER_COLORS = {
    "Human": "#2e7d32", "Http": "#9e9e9e", "SpoofedHttp": "#6d8fbf",
    "BrowserIdle": "#e0a030", "BrowserScripted": "#d1603d", "BrowserHumanlike": "#8e44ad",
}


def kind(col: str) -> str:
    if col in BOOL_COLS:
        return "boolean"
    if col in NUMERIC_COLS:
        return "numeric"
    return "text/categorical"


def load() -> pd.DataFrame:
    if not CLEAN.exists():
        sys.exit(f"{CLEAN} not found: run analysis/00_clean.py first")
    df = pd.read_csv(CLEAN, low_memory=False)
    for c in BOOL_COLS:
        df[c] = df[c].map({True: True, False: False, "True": True, "False": False}).astype("boolean")
    TAB.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(parents=True, exist_ok=True)
    return df