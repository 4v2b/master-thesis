#!/usr/bin/env python3
"""Крок 2 : структуга, розподіл класів, типи автоматизації, пропущені значення.

Вхідні дані: data/clean/dataset_clean.csv (from 00_clean.py).   pip install pandas matplotlib
Вихідні дані: data/clean/tables/*.csv and data/clean/fig/*.png
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from common import (EVENT_NA_COLS, FEATURES, FIG, LAYERS, META, TAB, TIER_COLORS, TIER_ORDER, kind, load)

pd.set_option("display.width", 200)
pd.set_option("display.max_rows", 200)


def savefig(fig: plt.Figure, name: str) -> None:
    fig.tight_layout()
    fig.savefig(FIG / name, dpi=200)
    plt.close(fig)

def analyze_numeric(df, humans, bots):
    numeric = [c for c in FEATURES if kind(c) == "numeric"]

    # Overall and human vs nonhuman statistics
    rows = []

    for feature in numeric:
        s = pd.to_numeric(df[feature], errors="coerce")
        h = pd.to_numeric(humans[feature], errors="coerce")
        b = pd.to_numeric(bots[feature], errors="coerce")

        rows.append({
            "feature": feature,
            "n": int(s.notna().sum()),
            "missing": int(s.isna().sum()),
            "mean": s.mean(),
            "median": s.median(),
            "std": s.std(),
            "human_mean": h.mean(),
            "human_median": h.median(),
            "human_std": h.std(),
            "nonhuman_mean": b.mean(),
            "nonhuman_median": b.median(),
            "nonhuman_std": b.std(),
        })

    pd.DataFrame(rows).to_csv(
        TAB / "numeric_statistics.csv", index=False
    )



    categorical = [
        c for c in FEATURES
        if kind(c) in ("categorical", "text/categorical", "boolean")
        and c != "UserAgent"
    ]

    # Human is one group, automation types are separate groups
    groups = [("human", humans)]

    automation_df = bots.copy()
    for client_type, group in automation_df.groupby("client_type"):
        groups.append((str(client_type), group))

    rows = []

    for feature in categorical:
        # One row per feature, category distributions stored in columns.
        row = {"feature": feature}

        for group_name, group in groups:
            values = group[feature].astype("string")
            counts = values.value_counts()
            total = int(values.notna().sum())

            if total == 0:
                row[group_name] = "No data"
                continue

            row[group_name] = "; ".join(
                f"{category}: {count / total * 100:.1f}%"
                for category, count in counts.items()
            )

        rows.append(row)

    pd.DataFrame(rows).to_csv(
        TAB / "categorical_by_client.csv",
        index=False
    )

def analyze_numeric_by_tier(df):
    tiers = [t for t in TIER_ORDER if t in set(df["tier"].dropna())]

    numeric = [
        c for c in FEATURES
        if kind(c) == "numeric"
    ]

    rows = []

    for feature in numeric:
        for tier in tiers:
            raw = df.loc[df["tier"] == tier, feature]
            values = pd.to_numeric(raw, errors="coerce").dropna()

            rows.append({
                "feature": feature,
                "tier": tier,
                "n": len(values),
                "n_missing": int(
                    pd.to_numeric(raw, errors="coerce").isna().sum()
                ),
                "mean": values.mean(),
                "std": values.std(),
                "median": values.median(),
                "q1": values.quantile(0.25),
                "q3": values.quantile(0.75),
                "min": values.min(),
                "max": values.max(),
            })

    pd.DataFrame(rows).to_csv(
        TAB / "numeric_statistics_by_tier.csv",
        index=False,
    )

def analyze_categorical(df):
    tiers = [t for t in TIER_ORDER if t in set(df["tier"].dropna())]

    categorical = [
        c for c in FEATURES
        if c != "UserAgent"
        and kind(c) in ("categorical", "text/categorical", "boolean")
    ]

    values = pd.DataFrame(index=categorical, columns=tiers, dtype=float)
    annotations = pd.DataFrame(index=categorical, columns=tiers, dtype=object)
    rows = []

    for feature in categorical:
        is_boolean = kind(feature) == "boolean"

        for tier in tiers:
            group = df.loc[df["tier"] == tier, feature].astype("string")
            valid = group.dropna()
            total = len(valid)

            row = {
                "feature": feature,
                "tier": tier,
                "n": len(group),
                "n_missing": int(group.isna().sum()),
                "n_unique": int(valid.nunique()),
                "dominant_value": None,
                "dominant_pct": np.nan,
                "true_count": np.nan,
                "true_pct": np.nan,
                "false_count": np.nan,
                "false_pct": np.nan,
            }

            if total == 0:
                annotations.loc[feature, tier] = "NA"
                rows.append(row)
                continue

            if is_boolean:
                normalized = valid.str.lower()
                true_count = int((normalized == "true").sum())
                false_count = int((normalized == "false").sum())
                true_pct = true_count / total * 100

                row.update({
                    "true_count": true_count,
                    "true_pct": round(true_pct, 2),
                    "false_count": false_count,
                    "false_pct": round(false_count / total * 100, 2),
                })

                values.loc[feature, tier] = true_pct
                annotations.loc[feature, tier] = f"True {true_pct:.1f}%"

            else:
                counts = valid.value_counts()
                dominant_value = str(counts.index[0])
                dominant_pct = counts.iloc[0] / total * 100

                row.update({
                    "dominant_value": dominant_value,
                    "dominant_pct": round(dominant_pct, 2),
                })

                values.loc[feature, tier] = dominant_pct

                # Обмежуємо довжину підпису, щоб графік залишався читабельним.
                short_value = (
                    dominant_value[:14] + "…"
                    if len(dominant_value) > 15
                    else dominant_value
                )
                annotations.loc[feature, tier] = (
                    f"{short_value}\n{dominant_pct:.1f}%"
                )

            rows.append(row)

    pd.DataFrame(rows).to_csv(
        TAB / "categorical_statistics.csv",
        index=False,
    )

    # Одна теплова карта для всіх категоріальних і булевих ознак.
    fig, ax = plt.subplots(
        figsize=(max(10, len(tiers) * 2.0), max(5, len(categorical) * 0.55))
    )

    matrix = values.to_numpy(dtype=float)
    masked = np.ma.masked_invalid(matrix)

    im = ax.imshow(
        masked,
        aspect="auto",
        vmin=0,
        vmax=100,
        cmap="YlGnBu",
    )

    ax.set_xticks(range(len(tiers)))
    ax.set_xticklabels(tiers, rotation=30, ha="right")
    ax.set_yticks(range(len(categorical)))
    ax.set_yticklabels(categorical)

    ax.set_title("Категоріальні та булеві ознаки за рівнями трафіку")
    ax.set_xlabel("Рівень трафіку")
    ax.set_ylabel("Ознака")

    for i in range(len(categorical)):
        for j in range(len(tiers)):
            annotation = annotations.iloc[i, j]
            if pd.notna(annotation):
                ax.text(
                    j, i, annotation,
                    ha="center",
                    va="center",
                    fontsize=7,
                )

    fig.colorbar(im, ax=ax, label="Частка домінантного значення / True (%)")
    fig.tight_layout()
    fig.savefig(FIG / "fig_categorical_by_tier.png", dpi=180)
    plt.close(fig)
    
def main() -> None:
    df = load()
    tiers = [t for t in TIER_ORDER if t in set(df["tier"])]
    humans = df[df["label"] == "human"]
    bots = df[df["label"] == "nonhuman"]

    # ------------------------------------------------------------ 3.2.1 structure
    rows = []
    for layer, cols in LAYERS.items():
        for c in cols:
            s = df[c]
            rows.append({
                "layer": layer, "column": c, "kind": kind(c),
                "n_missing": int(s.isna().sum()), "pct_missing": round(100 * s.isna().mean(), 1),
                "n_unique": int(s.nunique(dropna=True)),
            })
    structure = pd.DataFrame(rows)
    structure.to_csv(TAB / "structure.csv", index=False)

    print("=== 3.2.1 Structure ===")
    print(f"rows: {len(df)} | columns in file: {len(df.columns)} "
          f"({len(META)} identifiers/metadata + {len(FEATURES)} candidate features)")
    print("\nfeatures by layer and type:")
    print(pd.crosstab(structure["layer"], structure["kind"], margins=True).to_string())

    # ------------------------------------------------------------ 3.2.2 class distribution
    cls = df.groupby("label").size().rename("sessions").to_frame()
    cls["pct"] = (100 * cls["sessions"] / cls["sessions"].sum()).round(1)

    by_dev = (
        df.groupby(["label", "device"])
        .agg(sessions=("session_id", "size"),
             units=("user_id", lambda s: s.nunique()),
             profiles=("client_type", "nunique"))
        .reset_index()
    )
    # units = distinct people (human rows) ; profiles = distinct client_type (bot rows)
    by_dev.loc[by_dev["label"] == "human", "profiles"] = np.nan
    by_dev.loc[by_dev["label"] == "nonhuman", "units"] = np.nan
    by_dev = by_dev.rename(columns={"units": "people"})
    cls.to_csv(TAB / "class_distribution.csv")
    by_dev.to_csv(TAB / "class_by_device.csv", index=False)

    n_h, n_b = len(humans), len(bots)
    n_h_desk = int((humans["device"] == "desktop").sum())
    print("\n=== 3.2.2 Class distribution ===")
    print(cls.to_string())
    print("\nlabel x device (sessions / distinct people / distinct bot profiles):")
    print(by_dev.to_string(index=False))
    print(f"\nclass ratio bot:human = {n_b / n_h:.1f}:1 overall, "
          f"{n_b / max(n_h_desk, 1):.1f}:1 against desktop humans only")
    print(f"distinct people: {humans['user_id'].nunique()} "
          f"(desktop {humans[humans.device == 'desktop']['user_id'].nunique()}, "
          f"mobile {humans[humans.device == 'mobile']['user_id'].nunique()})")

    fig, ax = plt.subplots(1, 2, figsize=(10, 4))
    ax[0].bar(["Люди", "Боти"], [n_h, n_b], color=[TIER_COLORS["Human"], "#d1603d"])
    for i, v in enumerate([n_h, n_b]):
        ax[0].text(i, v, str(v), ha="center", va="bottom")
    ax[0].set_title("Сесії за класами")
    ax[0].set_ylabel("Кількість сесій")

    hd = humans.groupby("device").agg(sessions=("session_id", "size"), people=("user_id", "nunique"))
    x = np.arange(len(hd))
    ax[1].bar(x - 0.2, hd["sessions"], 0.4, label="сесії", color="#2e7d32")
    ax[1].bar(x + 0.2, hd["people"], 0.4, label="унікальні люди", color="#8bc34a")
    ax[1].set_xticks(x, [{"desktop": "ПК", "mobile": "Мобільні"}.get(d, d) for d in hd.index])
    for i, (s_, p_) in enumerate(zip(hd["sessions"], hd["people"])):
        ax[1].text(i - 0.2, s_, str(s_), ha="center", va="bottom")
        ax[1].text(i + 0.2, p_, str(p_), ha="center", va="bottom")
    ax[1].set_title("Люди за типом пристрою")
    ax[1].set_ylim(0, max(hd["sessions"].max(), 1) * 1.3)
    ax[1].legend(loc="upper right")
    savefig(fig, "fig_class_distribution.png")

    # ------------------------------------------------------------ 3.2.3 automation types
    types = (
        bots.groupby(["tier", "family", "client_type"]).size().rename("sessions").reset_index()
    )
    types["tier"] = pd.Categorical(types["tier"], categories=tiers, ordered=True)
    types = types.sort_values(["tier", "family", "client_type"]).reset_index(drop=True)
    tier_sum = (
        bots.groupby("tier").agg(sessions=("session_id", "size"), profiles=("client_type", "nunique"))
        .reindex([t for t in tiers if t != "Human"])
    )
    types.to_csv(TAB / "automation_types.csv", index=False)
    tier_sum.to_csv(TAB / "automation_tiers.csv")

    print("\n=== 3.2.3 Automation types ===")
    print(tier_sum.to_string())
    print()
    print(types.to_string(index=False))

    fig, ax = plt.subplots(figsize=(8, 0.34 * len(types) + 1.5))
    y = np.arange(len(types))[::-1]
    ax.barh(y, types["sessions"], color=[TIER_COLORS[str(t)] for t in types["tier"]])
    ax.set_yticks(y, types["client_type"], fontsize=8)
    for yi, v in zip(y, types["sessions"]):
        ax.text(v, yi, f" {v}", va="center", fontsize=8)
    handles = [plt.Rectangle((0, 0), 1, 1, color=TIER_COLORS[t]) for t in tiers if t != "Human"]
    ax.legend(handles, [t for t in tiers if t != "Human"], loc="lower right", fontsize=8)
    ax.set_xlabel("Кількість сесій")
    ax.set_title("Сесії за профілями ботів і рівнями складності")
    savefig(fig, "fig_automation_types.png")

    # ------------------------------------------------------------ 3.2.4 missing values
    js = df["JsExecuted"].fillna(False).astype(bool)
    miss = pd.DataFrame({
        "layer": [next(l for l, cols in LAYERS.items() if c in cols) for c in FEATURES],
        "missing_pct": df[FEATURES].isna().mean().mul(100).values,
        "missing_pct_when_js": (df[js][FEATURES].isna().mean().mul(100).values if js.any() else np.nan),
        "missing_pct_when_no_js": (df[~js][FEATURES].isna().mean().mul(100).values if (~js).any() else np.nan),
    }, index=FEATURES).round(1)

    def classify(r: pd.Series) -> str:
        if r["missing_pct"] == 0:
            return "none"
        if r["missing_pct"] == 100:
            return "ALL rows missing (column never filled?)"
        if np.nan_to_num(r["missing_pct_when_no_js"]) >= 95 and np.nan_to_num(r["missing_pct_when_js"]) <= 5:
            return "structural: client did not run JS"
        if r.name in EVENT_NA_COLS:
            return "by design: NA = no mouse/interaction event (or no JS)"
        if np.nan_to_num(r["missing_pct_when_js"]) > 5:
            return "CHECK: missing even when JS ran"
        return "partial"

    miss["nature"] = miss.apply(classify, axis=1)
    miss.to_csv(TAB / "missing_values.csv")

    by_tier = pd.DataFrame({t: df[df["tier"] == t][FEATURES].isna().mean() * 100 for t in tiers}).round(1)
    by_tier.to_csv(TAB / "missing_by_tier.csv")

    # JS ran but there was no mouse/interaction event: NA in these columns (an older -1 marker is counted too)
    jsr = df[js]
    no_event = pd.DataFrame({
        c: jsr.groupby("tier")[c].apply(lambda s: (s.isna() | (s == -1)).mean() * 100) for c in EVENT_NA_COLS
    }).reindex(tiers).round(1)
    no_event.to_csv(TAB / "no_event_by_tier.csv")

    print("\n=== 3.2.4 Missing values ===")
    print(f"sessions without JS execution: {int((~js).sum())} of {len(df)}")
    print(miss[miss["missing_pct"] > 0].to_string())
    print("\nfeatures needing a manual look:",
          list(miss.index[miss["nature"].str.startswith('CHECK')]) or "none")
    print("\nshare of sessions with no mouse/interaction event among sessions where JS ran (%):")
    print(no_event.to_string())

    fig, ax = plt.subplots(figsize=(8, 0.28 * len(FEATURES) + 2))
    im = ax.imshow(by_tier.values, aspect="auto", cmap="Blues", vmin=0, vmax=100)
    ax.set_xticks(range(len(tiers)), tiers, rotation=30, ha="right")
    ax.set_yticks(range(len(FEATURES)), FEATURES, fontsize=7)
    for i in range(by_tier.shape[0]):
        for j in range(by_tier.shape[1]):
            v = by_tier.values[i, j]
            if v >= 1:
                ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=6,
                        color="white" if v > 60 else "black")
    ax.set_title("Частка пропусків (%) за ознаками та рівнями")
    fig.colorbar(im, ax=ax, fraction=0.03)
    savefig(fig, "fig_missing_heatmap.png")
    
    analyze_numeric(df, humans, bots)
    analyze_categorical(df)
    #analyze_numeric_by_tier(df)

    print(f"\nSaved tables to {TAB}/ and figures to {FIG}/")


if __name__ == "__main__":
    main()