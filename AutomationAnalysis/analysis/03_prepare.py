#!/usr/bin/env python3
"""Крок 3 : похідні ознаки, кодування пропущених значень, замороження наборів ознак.

Вхідні дані: data/clean/dataset_clean.csv
Вихідні дані: data/clean/features.csv, data/clean/feature_sets.json

"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from common import load

pd.set_option("display.width", 200)

CHROMIUM_FAMILIES = {"chrome", "edge", "opera"}
BROWSER_FAMILIES = CHROMIUM_FAMILIES | {"firefox", "safari"}
MARKERS_KEEP = ["session_id", "label", "client_type", "user_id", "family", "tier", "group", "device", "is_bot", "_row"]


def tri(cond: pd.Series, evaluable: pd.Series) -> pd.Series:
    """1 = condition holds, 0 = it does not, -1 = it cannot be evaluated (e.g. no JS, no User-Agent)."""
    out = pd.Series(-1, index=cond.index, dtype="int64")
    out[evaluable & cond] = 1
    out[evaluable & ~cond] = 0
    return out


def main() -> None:
    df = load()
    f = pd.DataFrame(index=df.index)

    js = df["JsExecuted"].fillna(False).astype(bool)
    sua, spl, sla = df["ServerUaFamily"], df["ServerPlatform"], df["ServerLanguage"]
    jua, jpl, jla = df["JsUaFamily"], df["JsPlatform"], df["JsLanguage"]
    sec_ch = df["HasSecChUa"].fillna(False).astype(bool)

    # ---------------------------------------------------------------- Transport (from JA4_a)
    m = df["JA4_a"].str.extract(r"^([tqd])(\d{2})([di])(\d{2})(\d{2})([A-Za-z0-9]{2})$")
    parsed = m[0].notna()
    f["TlsVersion"] = pd.to_numeric(m[1])
    f["SniPresent"] = (m[2] == "d").astype(float).where(parsed)
    f["CipherCount"] = pd.to_numeric(m[3])
    f["ExtCount"] = pd.to_numeric(m[4])
    f["AlpnH2"] = (m[5] == "h2").astype(float).where(parsed)
    f["AlpnH1"] = (m[5] == "h1").astype(float).where(parsed)
    transport = ["TlsVersion", "SniPresent", "CipherCount", "ExtCount", "AlpnH2", "AlpnH1"]
    n_unparsed = int((~parsed).sum())
    for c in transport:
        f[c] = f[c].fillna(-1)

    # ---------------------------------------------------------------- HTTP
    f["HasAcceptLang"] = df["HasAcceptLang"].fillna(False).astype(int)
    f["HasSecChUa"] = sec_ch.astype(int)
    f["HasUserAgent"] = df["UserAgent"].notna().astype(int)
    f["UaHeadless"] = df["UserAgent"].fillna("").str.lower().str.contains("headless").astype(int)
    http = ["HasAcceptLang", "HasSecChUa", "HasUserAgent", "UaHeadless"]

    # ---------------------------------------------------------------- Browser / JS
    f["JsExecuted"] = js.astype(int)
    f["WebDriverDetected"] = df["WebDriverDetected"].fillna(False).astype(bool).astype(int)
    f["ResourceCount"] = df["ResourceCount"].fillna(0)
    f["OuterInnerDiff"] = df["OuterInnerDiff"].fillna(0)
    browser = ["JsExecuted", "WebDriverDetected", "ResourceCount", "OuterInnerDiff"]

    # ---------------------------------------------------------------- Behaviour
    for c in ["MouseMoves", "Clicks", "Scrolls", "KeyDowns", "Touches", "UntrustedEvents", "MouseDist"]:
        f[c] = df[c].fillna(0)  # NA only when JS did not run; JsExecuted tells that case apart
    f["NoInteraction"] = df["FirstInteractionMs"].isna().astype(int)
    f["NoStroke"] = df["MouseStraightness"].isna().astype(int)
    for c in ["FirstInteractionMs", "MouseStraightness", "MouseTimeStd"]:
        f[c] = df[c].fillna(-1)
    behaviour = [
        "MouseMoves", "Clicks", "Scrolls", "KeyDowns", "Touches", "UntrustedEvents", "MouseDist",
        "FirstInteractionMs", "MouseStraightness", "MouseTimeStd", "NoInteraction", "NoStroke",
    ]

    # ---------------------------------------------------------------- Timing (server-side)
    f["NoTiming"] = df["HtmlToCssDeltaMs"].isna().astype(int)
    for c in ["HtmlToCssDeltaMs", "IAT_Mean", "IAT_Std"]:
        f[c] = df[c].fillna(-1)
    timing = ["HtmlToCssDeltaMs", "IAT_Mean", "IAT_Std", "NoTiming"]

    # ---------------------------------------------------------------- Cross-layer (fixed rules)
    ev_js_ua = js & sua.notna() & jua.notna()
    f["UaFamilyMatch"] = tri((sua == jua), ev_js_ua)                       # HTTP UA vs navigator.userAgent family

    ev_plat = js & spl.notna() & jpl.notna()
    # Android: UA says "android", navigator.platform says "Linux armv..." -> equivalent
    f["PlatformMatch"] = tri((spl == jpl) | ((spl == "android") & (jpl == "linux")), ev_plat)

    ev_lang = js & sla.notna() & jla.notna()
    f["LanguageMatch"] = tri((sla == jla), ev_lang)                        # Accept-Language vs navigator.language

    f["JsUaMatch"] = tri(df["JsUaMatch"].fillna(False).astype(bool), df["JsUaMatch"].notna())  # full UA string

    # Chromium UA with no client hints
    f["ChromiumNoClientHints"] = tri(
        sua.isin(CHROMIUM_FAMILIES) & (spl != "ios") & ~sec_ch, sua.notna())

    # A browser User-Agent but no HTTP/2 negotiated
    f["BrowserUaNoH2"] = tri(sua.isin(BROWSER_FAMILIES) & (f["AlpnH2"] == 0), sua.notna() & parsed)

    f["HeaderConsistencyScore"] = df["HeaderConsistencyScore"].fillna(-1)  # sum of the three matches (legacy sum)
    cross = [
        "UaFamilyMatch", "PlatformMatch", "LanguageMatch", "JsUaMatch",
        "ChromiumNoClientHints", "BrowserUaNoH2", "HeaderConsistencyScore",
    ]

    feature_sets = {
        "Transport": transport, "HTTP": http, "Browser/JS": browser,
        "Behaviour": behaviour, "Timing": timing, "Cross-layer": cross,
    }
    excluded = {
        "ServerUaFamily / ServerPlatform / ServerLanguage / JsUaFamily / JsPlatform / JsPlatformRaw / JsLanguage":
            "ідентифікатори середовища; лише для формування ознак узгодженості між рівнями",
        "JA4_b / JA4_c":
            "відбитки клієнта, що можуть розкривати тип генератора трафіку; лише для діагностики",
        "Cores":
            "характеристика апаратного середовища; усі автоматизовані клієнти запускалися на одній машині",
        "UserAgent":
            "рядок User-Agent не використовується безпосередньо; на його основі сформовано ознаки HasUserAgent та UaHeadless",
        "session_id / label / client_type / user_id / family / tier / group / device":
            "ідентифікатори, цільова мітка та характеристики групування; не використовуються як ознаки",
    }

    out = df[MARKERS_KEEP].copy()
    out = pd.concat([out, f], axis=1)
    # kept for the shortcut checks
    out["x_ServerUaFamily"] = sua
    out["x_ServerPlatform"] = spl
    out["x_ServerLanguage"] = sla
    out["x_JA4_b"] = df["JA4_b"]
    out["x_Cores"] = df["Cores"]

    # Remove constant features automatically and keep them only as x_ diagnostic columns
    constant_features = {}

    for set_name, features in feature_sets.items():
        kept = []
        for c in features:
            values = out[c].dropna().unique()
            if len(values) <= 1:
                constant_features[c] = values[0] if len(values) == 1 else "all NA"
                x_col = f"x_{c}"
                if x_col not in out.columns:
                    out[x_col] = out[c]
                out.drop(columns=[c], inplace=True)
            else:
                kept.append(c)
        feature_sets[set_name] = kept

    if constant_features:
        excluded[" / ".join(constant_features.keys())] = (
            "ознаки мають одне й те саме значення в усьому очищеному наборі даних; "
            "вилучені з наборів ознак моделей і збережені під префіксом x_ для діагностичного аналізу"
        )

    out.to_csv("data/clean/features.csv", index=False)
    with open("data/clean/feature_sets.json", "w", encoding="utf-8") as fh:
        json.dump(
            {"feature_sets": feature_sets, "excluded": excluded},
            fh,
            indent=2,
            ensure_ascii=False,
        )

    # ================================================================ report
    all_feats = [c for cols in feature_sets.values() for c in cols]
    
    print("\n=== Constant-feature filtering ===")
    if constant_features:
        for c, value in constant_features.items():
            print(f"- {c}: {value}")
    else:
        print("none")
    
    grp = out["tier"].astype(str)
    hum = out["label"] == "human"
    grp = grp.where(~hum, "Human-" + out["device"])
    out["grp"] = grp
    order = ["Human-desktop", "Human-mobile", "Http", "SpoofedHttp", "BrowserIdle", "BrowserScripted", "BrowserHumanlike"]
    order = [g for g in order if g in set(grp)]

    print("=== Feature sets (frozen) ===")
    for k, v in feature_sets.items():
        print(f"{k:12s} ({len(v):2d}): {', '.join(v)}")
    print(f"total model features: {len(all_feats)}")

    print("\n=== Excluded from every set, and why ===")
    for k, v in excluded.items():
        print(f"- {k}: {v}")

    print("\n=== Checks ===")
    print(f"JA4_a not parsed: {n_unparsed} rows" + ("  <-- WARNING: transport features are -1 there" if n_unparsed else ""))
    cc_raw = df["CipherCount"]
    bad_cc = int(((cc_raw.notna()) & (f["CipherCount"] != cc_raw)).sum())
    print(f"CipherCount in the CSV differs from the JA4_a digits: {bad_cc} rows")

    print("\n=== Cross-layer features: share of sessions with value 1 (condition holds), % ===")
    print(pd.DataFrame({c: out.groupby("grp")[c].apply(lambda s: (s == 1).mean() * 100) for c in cross[:6]})
          .reindex(order).round(0).to_string())
    print("\n=== ... and share that could NOT be evaluated (-1), % ===")
    print(pd.DataFrame({c: out.groupby("grp")[c].apply(lambda s: (s == -1).mean() * 100) for c in cross[:6]})
          .reindex(order).round(0).to_string())

    print("\n=== Transport / HTTP basics by group (mean) ===")
    cols = ["AlpnH2", "AlpnH1", "SniPresent", "HasSecChUa", "HasAcceptLang", "UaHeadless", "WebDriverDetected"]
    cols = [c if c in out.columns else f"x_{c}" for c in cols]
    print(out.groupby("grp")[cols].mean().reindex(order).round(2).to_string())

    print("\n=== Humans: how often is there no mouse stroke / no interaction (by device), % ===")
    h = out[hum]
    print(h.groupby("device")[["NoStroke", "NoInteraction"]].mean().mul(100).round(1).to_string())

    print("\n=== DIAGNOSTIC: idle bots that nevertheless recorded interaction events ===")
    idle = out[(out["tier"] == "BrowserIdle") & (out["NoInteraction"] == 0)]
    if len(idle):
        print(idle[["session_id", "client_type", "MouseMoves", "Clicks", "Scrolls", "Touches", "FirstInteractionMs"]]
              .to_string(index=False))
        print("A bot with events usually means a real mouse/keyboard touched a headed window during the run.")
    else:
        print("none")

    print("\nSaved data/clean/features.csv and data/clean/feature_sets.json")


if __name__ == "__main__":
    main()