#!/usr/bin/env python3
"""Крок 1: очищення сирих даних, створення звіту.

Вхідні дані (незмінні):
    data/raw/dataset.csv      сесії, записані сервером
    data/raw/runs.csv         запуски ботів, записані оркестратором
Опційці дані (для власних тестів):
    data/own_user_ids.txt     власні браузери, один user_id на рядок
Вихідні дані (data/clean/):
    dataset_clean.csv, excluded.csv, cleaning_log.csv, missing_sessions.csv, raw_manifest.txt

pip install pandas
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")

# ------------------------------------------------------------------ configuration
RAW = Path("data/raw")
OUT = Path("data/clean")
DATASET = RAW / "dataset.csv"
RUNS = RAW / "runs.csv"
OWN_IDS_FILE = Path("data/own_user_ids.txt")

MAX_SESSIONS_PER_PERSON = 3     # per user_id (one browser); file order = chronological order
MIN_SESSIONS_PER_PROFILE = 30   # bot profiles below this are reported

# Link-preview crawlers and automation markers that must never appear in the human class.
PREVIEW_AGENTS = (
    "telegrambot", "discordbot", "whatsapp", "slackbot", "facebookexternalhit", "facebot",
    "twitterbot", "linkedinbot", "skypeuripreview", "googlebot", "bingbot", "applebot",
)
AUTOMATION_MARKERS = (
    "headlesschrome", "python-requests", "curl/", "scrapy", "playwright", "puppeteer", "selenium",
)

EXPECTED_COLUMNS = [
    "session_id", "label", "client_type", "user_id",
    "JA4_a", "JA4_b", "JA4_c", "CipherCount",
    "UserAgent", "HasAcceptLang", "HasSecChUa", "ServerUaFamily", "ServerPlatform", "ServerLanguage",
    "JsExecuted", "JsUaFamily", "JsPlatformRaw", "JsPlatform", "JsLanguage", "JsUaMatch",
    "HeaderConsistencyScore", "HtmlToCssDeltaMs", "IAT_Mean", "IAT_Std", "ResourceCount",
    "WebDriverDetected", "Cores", "OuterInnerDiff",
    "MouseMoves", "Clicks", "Scrolls", "KeyDowns", "Touches", "UntrustedEvents", "FirstInteractionMs",
    "MouseDist", "MouseStraightness", "MouseTimeStd",
]
ID_COLS = ["session_id", "label", "client_type", "user_id"]
BOOL_COLS = ["HasAcceptLang", "HasSecChUa", "JsExecuted", "JsUaMatch", "WebDriverDetected"]
NUMERIC_COLS = [
    "CipherCount", "HeaderConsistencyScore", "HtmlToCssDeltaMs", "IAT_Mean", "IAT_Std", "ResourceCount",
    "Cores", "OuterInnerDiff", "MouseMoves", "Clicks", "Scrolls", "KeyDowns", "Touches",
    "UntrustedEvents", "FirstInteractionMs", "MouseDist", "MouseStraightness", "MouseTimeStd",
]
TEXT_COLS = [
    "JA4_a", "JA4_b", "JA4_c", "UserAgent", "ServerUaFamily", "ServerPlatform", "ServerLanguage",
    "JsUaFamily", "JsPlatformRaw", "JsPlatform", "JsLanguage",
]
DEVICE_BY_PLATFORM = {
    "android": "mobile", "ios": "mobile",
    "windows": "desktop", "macos": "desktop", "linux": "desktop",
}


# ------------------------------------------------------------------ helpers
def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_dataset() -> pd.DataFrame:
    # Everything is read as text first: "NA" is structural (client did not run JS / send the header),
    # it is not a random gap, so it must be converted deliberately and never imputed.
    df = pd.read_csv(DATASET, dtype=str, keep_default_na=False, encoding="utf-8")

    missing = [c for c in EXPECTED_COLUMNS if c not in df.columns]
    if missing:
        sys.exit(
            f"dataset.csv is missing columns: {missing}\n"
            "It was probably collected with an older schema. Do not mix it with the final data."
        )
    extra = [c for c in df.columns if c not in EXPECTED_COLUMNS]
    if extra:
        print(f"WARNING: unexpected extra columns ignored: {extra}")

    df = df[EXPECTED_COLUMNS].copy()
    df["_row"] = range(len(df))  # file order is the only time information

    for c in ID_COLS:
        df[c] = df[c].str.strip().str.strip('"').str.strip()
    df["label"] = df["label"].str.lower()

    for c in TEXT_COLS:
        df[c] = df[c].where(~df[c].isin(["NA", ""]))
    for c in NUMERIC_COLS:
        df[c] = pd.to_numeric(df[c].where(~df[c].isin(["NA", "NaN", ""])), errors="coerce")
    for c in BOOL_COLS:
        df[c] = df[c].map({"True": True, "False": False}).astype("boolean")

    df["device"] = df["ServerPlatform"].map(DEVICE_BY_PLATFORM).fillna("unknown")
    return df


def load_runs() -> pd.DataFrame:
    runs = pd.read_csv(RUNS, dtype=str, keep_default_na=False, encoding="utf-8")
    needed = ["session_id", "client_type", "family", "tier", "ok"]
    missing = [c for c in needed if c not in runs.columns]
    if missing:
        sys.exit(f"runs.csv is missing columns: {missing}")
    runs["ok"] = runs["ok"].str.strip().str.lower().eq("true")
    return runs.drop_duplicates("session_id", keep="last")


# ------------------------------------------------------------------ main
def main() -> None:
    for p in (DATASET, RUNS):
        if not p.exists():
            sys.exit(f"missing input: {p}  (copy the frozen files into {RAW}/)")
    OUT.mkdir(parents=True, exist_ok=True)

    # 0.1 manifest: proves which exact files the thesis numbers came from
    manifest = [f"{sha256(p)}  {p.name}  rows={sum(1 for _ in p.open('rb')) - 1}" for p in (DATASET, RUNS)]
    (OUT / "raw_manifest.txt").write_text("\n".join(manifest) + "\n", encoding="utf-8")

    df = load_dataset()
    runs = load_runs()
    raw_ids = set(df["session_id"])

    own_ids = set()
    if OWN_IDS_FILE.exists():
        own_ids = {l.strip() for l in OWN_IDS_FILE.read_text(encoding="utf-8").splitlines() if l.strip()}

    excluded_parts: list[pd.DataFrame] = []
    log_rows: list[dict] = []

    # Cleaning logs
    def record(name: str, why: str, dropped: int, frame: pd.DataFrame) -> None:
        log_rows.append({
            "Етап": name, 
            "Причина": why, 
            "Відсіяно": dropped, 
            "Залишок рядків": len(frame),
            "Люди": int((frame["label"] == "human").sum()),
            "Боти": int((frame["label"] == "nonhuman").sum()),
        })

    def step(name: str, frame: pd.DataFrame, drop_mask: pd.Series, why: str) -> pd.DataFrame:
        drop_mask = drop_mask.fillna(False).astype(bool)
        if drop_mask.any():
            part = frame[drop_mask].copy()
            part["exclude_reason"] = why
            excluded_parts.append(part)
        kept = frame[~drop_mask]
        record(name, why, int(drop_mask.sum()), kept)
        return kept

    record("S0 raw", "Початковий масив", 0, df)

    is_h = lambda f: f["label"] == "human"
    is_b = lambda f: f["label"] == "nonhuman"

    # S1 labels
    df = step("S1 label", df, ~df["label"].isin(["human", "nonhuman"]), "Некоректна мітка (ані людина, ані бот)")

    # S2 duplicates
    df = step("S2 duplicates", df, df.duplicated("session_id", keep="first"), "Дублікат ідентифікатора сесії")

    # S3 humans that are really crawlers / automation
    ua = df["UserAgent"].fillna("").str.lower()
    markers = PREVIEW_AGENTS + AUTOMATION_MARKERS
    bad_ua = ua.apply(lambda u: any(m in u for m in markers))
    df = step("S3 human crawler UA", df, is_h(df) & bad_ua, "Сесія людини з UA сканера/автоматизації")

    # S4 humans that never ran JavaScript
    no_js = ~df["JsExecuted"].fillna(False).astype(bool)
    df = step("S4 human no JS", df, is_h(df) & no_js, "Сесія людини без виконання JavaScript")

    # Candidates for own browser
    h_now = df[is_h(df)]
    candidates = (
        h_now.groupby("user_id")
        .agg(sessions=("session_id", "size"), device=("device", "first"),
             first_row=("_row", "min"), user_agent=("UserAgent", "first"))
        .sort_values("sessions", ascending=False)
        .head(15)
    )

    # S5 own test sessions
    df = step("S5 own sessions", df, is_h(df) & df["user_id"].isin(own_ids), "Власний тестовий браузер (own_user_ids.txt)")


   # S6 humans without a usable client type
    df = step("S6 human no UA", df, is_h(df) & (df["client_type"].isin(["", "unknown"])),
              "Сесія людини без типу клієнта (відсутній UA)")

    # S7 bots must come from a successful launch
    df = step("S7a bot not in runs", df, is_b(df) & ~df["session_id"].isin(runs["session_id"]),
              "Бот відсутній у логах runs.csv (сирота)")
    failed = set(runs.loc[~runs["ok"], "session_id"])
    df = step("S7b bot run failed", df, is_b(df) & df["session_id"].isin(failed),
              "Збій запуску в оркестраторі")
    
    meta = runs[["session_id", "client_type", "family", "tier"]].rename(columns={"client_type": "run_client_type"})
    df = df.merge(meta, on="session_id", how="left")
    df = step("S7c bot type mismatch", df, is_b(df) & (df["client_type"] != df["run_client_type"]),
              "Розбіжність client_type між файлами")

    # S8 cap sessions per person
    rank = df[is_h(df)].groupby("user_id").cumcount()
    over = pd.Series(False, index=df.index)
    over.loc[rank.index[rank >= MAX_SESSIONS_PER_PERSON]] = True
    df = step("S8 per-person cap", df, over, f"Понад {MAX_SESSIONS_PER_PERSON} сесій від одного користувача")

    # metadata (not model features)
    df["family"] = df["family"].where(is_b(df), "human")
    df["tier"] = df["tier"].where(is_b(df), "Human")
    df["group"] = df["user_id"].where(is_h(df), "bot:" + df["family"].astype(str))
    df["is_bot"] = is_b(df).astype(int)
    df = df.drop(columns=["run_client_type"])

    # sessions with OK status but never reached the dataset
    missing = runs[runs["ok"] & ~runs["session_id"].isin(raw_ids)]

    # ---- save
    df.to_csv(OUT / "dataset_clean.csv", index=False)
    pd.DataFrame(log_rows).to_csv(OUT / "cleaning_log.csv", index=False)
    missing.to_csv(OUT / "missing_sessions.csv", index=False)
    if excluded_parts:
        pd.concat(excluded_parts).to_csv(OUT / "excluded.csv", index=False)
    else:
        pd.DataFrame().to_csv(OUT / "excluded.csv", index=False)

    # ---- report
    pd.set_option("display.width", 200)
    pd.set_option("display.max_colwidth", 70)
    h = df[is_h(df)]
    b = df[is_b(df)]
    warnings: list[str] = []

    print("\n=== Cleaning funnel (also in cleaning_log.csv) ===")
    print(pd.DataFrame(log_rows).to_string(index=False))

    print("\n=== Final composition ===")
    print(f"rows: {len(df)} | humans: {len(h)} ({h['user_id'].nunique()} unique user_id) | bots: {len(b)}")

    print("\n=== label x device ===")
    print(pd.crosstab(df["label"], df["device"], margins=True).to_string())

    print("\n=== label x tier ===")
    print(pd.crosstab(df["tier"], df["label"], margins=True).to_string())

    print("\n=== Bot sessions per profile ===")
    per_profile = b.groupby(["tier", "family", "client_type"]).size().rename("sessions").reset_index()
    print(per_profile.to_string(index=False))
    low = per_profile[per_profile["sessions"] < MIN_SESSIONS_PER_PROFILE]
    for _, r in low.iterrows():
        warnings.append(f"profile {r['client_type']} has only {r['sessions']} sessions (< {MIN_SESSIONS_PER_PROFILE})")

    print("\n=== Humans: browser family x device (diversity) ===")
    print(pd.crosstab(h["ServerUaFamily"].fillna("NA"), h["device"], margins=True).to_string())

    print("\n=== Humans: sessions per user_id ===")
    print(h.groupby("user_id").size().value_counts().sort_index().rename("n_people").to_string())

    print("\n=== Candidates for YOUR OWN browsers (most sessions first) ===")
    print("Put your own user_id values into data/own_user_ids.txt and re-run if you see yourself here.")
    print(candidates.to_string())

    print("\n=== Launched OK but missing from dataset.csv (collection failures) ===")
    if len(missing):
        print(missing.groupby("client_type").size().rename("missing").to_string())
    else:
        print("none")

    # ---- warnings
    for lab in ("human", "nonhuman"):
        for dev in ("desktop", "mobile"):
            n = int(((df["label"] == lab) & (df["device"] == dev)).sum())
            if n == 0:
                warnings.append(f"empty cell: label={lab}, device={dev} -> device would equal the label")
    if h["user_id"].nunique() < 30:
        warnings.append(f"only {h['user_id'].nunique()} distinct human user_id (< 30): intervals will be wide")
    if int((h["device"] == "desktop").sum()) < 50:
        warnings.append("fewer than 50 desktop human sessions: the main comparison will be weak")

    print("\n=== Warnings ===")
    print("\n".join(f"- {w}" for w in warnings) if warnings else "none")
    print(f"\nSaved to {OUT}/")


if __name__ == "__main__":
    main()
