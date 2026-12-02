#!/usr/bin/env python3
"""
analysis/04_models.py -- експеримент для розділу 3.3.

Вхід (з 03_prepare.py): data/clean/features.csv, data/clean/feature_sets.json
Вихід: data/analysis/models/
    hypotheses.md, run_config.json    протокол і визначення наборів
    cv_predictions.csv                OOF scores/пороги (для відтворення; з нього рахується все нижче)
    folds_summary.csv                 склад 5 outer fold (сесії, групи, families)
    results_main.csv                  12 наборів x 2 моделі x {all, human_vs_browser}:
                                      ROC-AUC, test recall/FPR з ДІ, TP/TN/FP/FN, PR-AUC
    results_summary.csv               компактна версія results_main для таблиць
    contrasts.csv                     8 контрастів: Delta ROC-AUC + 95% bootstrap-ДІ + verdict
    hypotheses_summary.csv / .md      зведення H1-H3 (Hypothesis | Contrast | LR | RF | Verdict)
    strata_key_sets.csv               частка позначених сесій по стратах (3 ключові набори)
    lofo.csv                          LOFO aggregate (mean/sd по families), 3 ключові набори
    lofo_by_family.csv                LOFO по automation families
    figures/metrics/
        fig_roc_levels_{logreg,rf}.png     ROC: рівні | бандли (all)
        fig_pr_levels_{logreg,rf}.png      PR: рівні | бандли (all)
        fig_roc_ablation_{logreg,rf}.png   ROC: Combined / minus_CrossLayer / noDirect (all | human_vs_browser)
        fig_metrics_compare[_hvb].png      ROC-AUC / PR-AUC по наборах
    figures/cm/fig_cm_*.png                confusion matrix (Combined + ключові набори)
    figures/fig_lofo_{logreg,rf}.png       LOFO по automation families

Протокол: 5-fold StratifiedGroupKFold (human -> user_id, automation -> family), однакові split'и;
поріг лише з inner 3-fold grouped OOF на train (FPR<=5%, positive = nonhuman); без tuning.
Гіпотези перевіряються лише за ROC-AUC (bootstrap); PR-AUC, recall/FPR - описові.
Запуск:  python analysis/04_models.py
         python analysis/04_models.py --from-predictions [--skip-lofo]   (без перенавчання CV)
"""

import argparse
import datetime as dt
import json
import warnings
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score, roc_curve
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

SEED, N_SPLITS, INNER_SPLITS, FPR_TARGET = 42, 5, 3, 0.05
MODELS = ["LogReg", "RandomForest"]
SUBSETS = ["all", "human_vs_browser"]
SINGLES = ["Transport", "HTTP", "Browser/JS", "Behaviour", "Timing", "Cross-layer"]
DIRECT = ["WebDriverDetected", "JsExecuted", "UaHeadless"]
KEY_SETS = ["Combined", "Combined_minus_CrossLayer", "Combined_noDirect"]
FORBIDDEN = {"session_id", "label", "client_type", "user_id", "family", "tier",
             "device", "JA4_b", "JA4_c", "Cores", "group", "is_bot", "_row"}

BUNDLES = ["Server_side", "Client_side", "Combined_minus_CrossLayer", "Combined"]
FS_ORDER = SINGLES + ["Server_side", "Client_side", "Combined_minus_CrossLayer", "Combined",
                      "Combined_noDirect", "Combined_minus_CrossLayer_noDirect"]
TAG = {"LogReg": "logreg", "RandomForest": "rf"}
SUFFIX = {"all": "", "human_vs_browser": "_hvb"}
B_RATES = 500


HYPOTHESES = """# Гіпотези, критерії та протокол

Дата: {date}.

- **H1.** `Combined` кращий за КОЖЕН із шести окремих рівнів.
- **H2.** `Combined` кращий за `Combined_minus_CrossLayer` (додаткова цінність cross-layer ознак).
- **H3.** `Combined` кращий за `Combined_noDirect` (внесок прямих індикаторів {direct}).

Критерій контрасту (a vs b): Delta = ROC-AUC(a) - ROC-AUC(b) на pooled OOF scores з 95% percentile-bootstrap-ДІ.
Ресемплінг: human-групи (user_id) і automation families; однакові ресемпли для a і b.
Вердикт моделі: `a>b`, якщо ДІ > 0; `a<b`, якщо ДІ < 0; інакше `inconclusive`.
Вердикт гіпотези - за обома моделями; розбіжність моделей описується як залежність від моделі.
Основний зріз для H2/H3 - human_vs_browser; обидва зрізи (all, human_vs_browser) звітуються.

PR-AUC, test recall/FPR звітуються описово і у вердикт не входять.
Test recall/FPR - при порозі, обраному без test fold; вони НЕ називаються "recall при FPR<=5%".
""".replace("{direct}", ", ".join(DIRECT))

# ----------------------------------------------------------------------------- дані
def build_sets(raw, cols):
    def get(name):
        hit = [k for k in raw if k.lower().startswith(name.lower())]
        if not hit:
            raise ValueError(f"немає рівня {name} у feature_sets.json: {list(raw)}")
        return list(raw[hit[0]])

    def union(*ls):
        return list(dict.fromkeys(c for l in ls for c in l))

    s = {n: get(n) for n in SINGLES}
    server = union(s["Transport"], s["HTTP"], s["Timing"])
    client = union(s["Browser/JS"], s["Behaviour"])
    nocross = union(server, client)
    full = union(nocross, s["Cross-layer"])
    assert all(c in full for c in DIRECT), "прямі індикатори відсутні в наборах"
    s.update({"Server_side": server, "Client_side": client,
              "Combined_minus_CrossLayer": nocross, "Combined": full,
              "Combined_noDirect": [c for c in full if c not in DIRECT],
              "Combined_minus_CrossLayer_noDirect": [c for c in nocross if c not in DIRECT]})
    for name, fs in s.items():
        bad = (FORBIDDEN & set(fs)) | {c for c in fs if c.startswith("x_")} | (set(fs) - set(cols))
        if bad:
            raise ValueError(f"{name}: заборонені/відсутні колонки {bad}")
    return s

def load_data(args):
    df = pd.read_csv(args.features)
    raw = json.load(open(args.feature_sets, encoding="utf-8"))
    sets = build_sets(raw.get("feature_sets", raw), set(df.columns))
    lab = df["label"].astype(str).str.lower()
    assert set(lab) <= {"human", "nonhuman"}, set(lab)
    y = (lab == "nonhuman").astype(int).to_numpy()
    assert not df.loc[y == 0, "user_id"].isna().any() and not df.loc[y == 1, "family"].isna().any()
    groups = np.where(y == 1, "a:" + df["family"].astype(str), "h:" + df["user_id"].astype(str))
    tier = df["tier"].astype(str)
    is_browser = ((y == 1) & tier.str.startswith("Browser")).to_numpy()
    stratum = np.where(y == 1, tier.to_numpy(), "Human-" + df["device"].astype(str).to_numpy())
    X = df[list(dict.fromkeys(c for fs in sets.values() for c in fs))].astype(float)
    print(pd.crosstab(df["label"], tier).to_string())
    print(f"human sessions={int((y == 0).sum())}, human groups={len(set(groups[y == 0]))}, "
          f"families={len(set(groups[y == 1]))}, prevalence={y.mean():.3f}")
    return df, X, y, groups, is_browser, stratum, sets

# ----------------------------------------------------------------------------- моделі й поріг
def make_model(name):
    if name == "LogReg":
        return make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                             LogisticRegression(max_iter=2000, random_state=SEED))
    return make_pipeline(SimpleImputer(strategy="median"),
                         RandomForestClassifier(n_estimators=300, min_samples_leaf=5,
                                                class_weight="balanced",
                                                random_state=SEED, n_jobs=-1))

def fit_and_score(name, X, y, groups, tr, te):
    """Поріг ТІЛЬКИ з inner grouped OOF на train (FPR<=5%), потім scores на test."""
    Xt, yt, gt = X[tr], y[tr], groups[tr]
    k = min(INNER_SPLITS, len(set(gt[yt == 1])), len(set(gt[yt == 0])))
    if k < 2:
        raise ValueError("замало груп у train для inner CV")
    oof = np.full(len(tr), np.nan)
    for a, b in StratifiedGroupKFold(k, shuffle=True, random_state=SEED).split(Xt, yt, gt):
        oof[b] = make_model(name).fit(Xt[a], yt[a]).predict_proba(Xt[b])[:, 1]
    fpr, _, thr = roc_curve(yt, oof)
    thr = float(thr[np.where(fpr <= FPR_TARGET)[0][-1]])
    s = make_model(name).fit(Xt, yt).predict_proba(X[te])[:, 1]
    return s, thr

# ----------------------------------------------------------------------------- metrics
def safe_roc(y, s):
    try:
        return roc_auc_score(y, s)
    except ValueError:
        return np.nan


def boot_rate(g, B, rng):
    """95% ДІ частки pred=1; ресемплінг груп (human: user_id; боти: family)."""
    s = g.groupby("group")["pred"].agg(["sum", "count"])
    idx = rng.integers(0, len(s), size=(B, len(s)))
    est = s["sum"].to_numpy()[idx].sum(1) / s["count"].to_numpy()[idx].sum(1)
    return tuple(np.percentile(est, [2.5, 97.5]))

def subset_rows(d, name):
    return d if name == "all" else d[(d.y == 0) | d.is_browser]

def results_main(pred, B):
    rng, rows = np.random.default_rng(SEED), []
    for (m, fs), g in pred.groupby(["model", "feature_set"], sort=False):
        for sn in SUBSETS:
            d = subset_rows(g, sn)
            roc = safe_roc(d.y, d.score)
            fold = [roc_auc_score(f.y, f.score) for _, f in d.groupby("fold") if f.y.nunique() == 2]
            h, b = d[d.y == 0], d[d.y == 1]
            fl, fh = boot_rate(h, B, rng)
            rl, rh = boot_rate(b, B, rng)
            rows.append({"model": m, "feature_set": fs, "subset": sn,
                         "roc_auc": roc,
                         "roc_auc_fold_mean": np.mean(fold), "roc_auc_fold_sd": np.std(fold, ddof=1),
                         "test_recall": b.pred.mean(), "recall_ci_low": rl, "recall_ci_high": rh,
                         "test_fpr": h.pred.mean(), "fpr_ci_low": fl, "fpr_ci_high": fh,
                         "tp": int(b.pred.sum()), "fn": int((1 - b.pred).sum()),
                         "fp": int(h.pred.sum()), "tn": int((1 - h.pred).sum()),
                         "n_human": len(h), "n_nonhuman": len(b),
                         "prevalence": d.y.mean(), "pr_auc": average_precision_score(d.y, d.score)})
    return pd.DataFrame(rows)

def contrasts(pred, B):
    """8 контрастів (6 для H1 + H2 + H3); Delta ROC-AUC, bootstrap по групах"""
    cons = [("H1", "Combined", s) for s in SINGLES]
    cons += [
        ("H2", "Combined", "Combined_minus_CrossLayer"),
        ("H3", "Combined", "Combined_noDirect"),
    ]
    need = sorted({n for _, a, b in cons for n in (a, b)})
    rng, rows = np.random.default_rng(SEED), []
    for m in MODELS:
        pm = pred[pred.model == m]
        wide = pm.pivot(index="row", columns="feature_set", values="score")
        meta = pm.drop_duplicates("row").set_index("row").loc[wide.index]
        for sn in SUBSETS:
            keep = np.ones(len(meta), bool) if sn == "all" else ((meta.y == 0) | meta.is_browser).to_numpy()
            W = {n: wide[n].to_numpy()[keep] for n in need}
            y, g = meta.y.to_numpy()[keep], meta.group.to_numpy()[keep]
            gi = {u: np.where(g == u)[0] for u in np.unique(g)}
            hum = np.array([u for u in gi if u.startswith("h:")])
            fam = np.array([u for u in gi if u.startswith("a:")])
            print(f"[contrasts] {m}/{sn}: human groups={len(hum)}, families={len(fam)}, B={B}")
            point = {n: roc_auc_score(y, W[n]) for n in need}
            boot = {n: np.full(B, np.nan) for n in need}
            for i in range(B):
                idx = np.concatenate([gi[u] for u in np.concatenate(
                    [rng.choice(hum, len(hum)), rng.choice(fam, len(fam))])])
                if y[idx].min() == y[idx].max():
                    continue
                for n in need:
                    boot[n][i] = roc_auc_score(y[idx], W[n][idx])
            for h, a, b in cons:
                d = boot[a] - boot[b]
                d = d[~np.isnan(d)]
                lo, hi = np.percentile(d, [2.5, 97.5]) if len(d) > 20 else (np.nan, np.nan)
                verdict = ("n/a" if np.isnan(lo) else "a>b" if lo > 0 else "a<b" if hi < 0
                           else "inconclusive")
                rows.append({"hypothesis": h, "a": a, "b": b, "model": m, "subset": sn,
                             "metric": "roc_auc", "value_a": point[a], "value_b": point[b],
                             "delta": point[a] - point[b], "ci_low": lo, "ci_high": hi,
                             "verdict": verdict, "n_human_groups": len(hum), "n_families": len(fam)})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- CV, LOFO, figures
def run_cv(X, y, groups, sets, flags, out):
    folds = list(StratifiedGroupKFold(N_SPLITS, shuffle=True, random_state=SEED).split(X, y, groups))
    fold_of = np.full(len(y), -1)
    for k, (tr, te) in enumerate(folds):
        assert not set(groups[tr]) & set(groups[te]) and len(np.unique(y[te])) == 2, \
            f"fold {k}: замало families для {N_SPLITS}-fold grouped CV"
        fold_of[te] = k
        print(f"fold {k}: test={len(te)} human={int((y[te] == 0).sum())} "
              f"nonhuman={int(y[te].sum())} groups={len(set(groups[te]))}")
    rows = []
    for fs, cols in sets.items():
        Xf = X[cols].to_numpy()
        for m in MODELS:
            print(f"[CV] {fs:36s} {m}")
            for k, (tr, te) in enumerate(folds):
                s, thr = fit_and_score(m, Xf, y, groups, tr, te)
                rows.append(pd.DataFrame({
                    "row": te, "fold": k, "model": m, "feature_set": fs, "y": y[te],
                    "group": groups[te], "score": s, "threshold": thr, "pred": (s >= thr).astype(int),
                    "is_browser": flags["browser"][te], "stratum": flags["stratum"][te]}))
    pred = pd.concat(rows, ignore_index=True)
    return pred, fold_of


def run_lofo(X, y, groups, sets, fold_of):
    """Test = family f + human-fold k=i%5 (невидимі користувачі); тільки KEY_SETS."""
    rows = []
    for fs in KEY_SETS:
        Xf = X[sets[fs]].to_numpy()
        for m in MODELS:
            print(f"[LOFO] {fs:30s} {m}")
            for i, fam in enumerate(sorted(set(groups[y == 1]))):
                te = np.where((groups == fam) | ((y == 0) & (fold_of == i % N_SPLITS)))[0]
                tr = np.setdiff1d(np.arange(len(y)), te)
                s, thr = fit_and_score(m, Xf, y, groups, tr, te)
                p = (s >= thr).astype(int)
                roc = safe_roc(y[te], s)
                rows.append({"model": m, "feature_set": fs, "family": fam[2:], "roc_auc": roc,
                             "test_recall": p[y[te] == 1].mean(),
                             "test_fpr": p[y[te] == 0].mean(), "n_nonhuman": int((y[te] == 1).sum()),
                             "n_human": int((y[te] == 0).sum()), "human_fold": i % N_SPLITS})
    pf = pd.DataFrame(rows)
    cols = ["roc_auc", "test_recall", "test_fpr"]
    a = pf.groupby(["model", "feature_set"], sort=False)[cols].agg(["mean", "std"])
    a.columns = [f"{c}_{s}" for c, s in a.columns]
    a["n_families"] = pf.groupby(["model", "feature_set"], sort=False).size()
    return pf, a.reset_index()


def plot_roc(ax, d, names, title):
    for fs in names:
        g = d[d.feature_set == fs]
        if g.y.nunique() < 2:
            continue
        x, t, _ = roc_curve(g.y, g.score)
        (ln,) = ax.plot(x, t, label=f"{fs} ({roc_auc_score(g.y, g.score):.3f})")
        ax.scatter(g[g.y == 0].pred.mean(), g[g.y == 1].pred.mean(), color=ln.get_color(), zorder=3)
    ax.plot([0, 1], [0, 1], "k:", lw=0.8)
    ax.axvline(FPR_TARGET, color="grey", ls="--", lw=0.8)
    ax.set(xlabel="FPR", ylabel="TPR", title=title)
    ax.legend(fontsize=7, loc="lower right")
    ax.grid(alpha=0.3)


def _save(fig, path):
    fig.tight_layout(); fig.savefig(path, dpi=200); plt.close(fig)


def plot_pr(ax, d, names, title):
    """PR з pooled OOF; точка = обраний поріг; пунктир = prevalence."""
    for fs in names:
        g = d[d.feature_set == fs]
        if g.y.nunique() < 2:
            continue
        p, r, _ = precision_recall_curve(g.y, g.score)
        (ln,) = ax.plot(r, p, label=f"{fs} ({average_precision_score(g.y, g.score):.3f})")
        tp, fp = int(g[g.y == 1].pred.sum()), int(g[g.y == 0].pred.sum())
        if tp + fp:
            ax.scatter(tp / (g.y == 1).sum(), tp / (tp + fp), color=ln.get_color(), zorder=3)
    ax.axhline(d.y.mean(), color="k", ls=":", lw=0.8, label=f"prevalence = {d.y.mean():.2f}")
    ax.set(xlabel="Recall", ylabel="Precision", title=title, ylim=(0, 1.02))
    ax.legend(fontsize=7, loc="lower left"); ax.grid(alpha=0.3)


def figures_curves(pred, model, out):
    pm, tag = pred[pred.model == model], TAG[model]
    for sn in ["all"]:                      # рівні/бандли: лише all
        d, sx = subset_rows(pm, sn), SUFFIX[sn]
        for kind, fn in (("roc", plot_roc), ("pr", plot_pr)):
            fig, ax = plt.subplots(1, 2, figsize=(12, 5))
            fn(ax[0], d, SINGLES + ["Combined"], f"{model}: окремі рівні ({sn})")
            fn(ax[1], d, BUNDLES, f"{model}: бандли ({sn})")
            _save(fig, out / f"fig_{kind}_levels_{tag}{sx}.png")
    names = ["Combined", "Combined_minus_CrossLayer", "Combined_noDirect"]      # H2 і H3
    fig, ax = plt.subplots(1, 2, figsize=(12, 5))
    for a, sn in zip(ax, SUBSETS):
        plot_roc(a, subset_rows(pm, sn), names, f"{model}: абляція ({sn}); точки = обраний поріг")
    _save(fig, out / f"fig_roc_ablation_{tag}.png")


def cm_counts(d):
    """[[TN, FP], [FN, TP]]; positive = nonhuman; 5 test fold sums."""
    h, b = d[d.y == 0], d[d.y == 1]
    return np.array([[int((h.pred == 0).sum()), int(h.pred.sum())],
                     [int((b.pred == 0).sum()), int(b.pred.sum())]])


def plot_cm(ax, cm, title):
    rate = cm / cm.sum(1, keepdims=True)
    ax.imshow(rate, vmin=0, vmax=1, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, f"{cm[i, j]}\n({rate[i, j]:.1%})", ha="center", va="center",
                    color="white" if rate[i, j] > 0.5 else "black")
    lab = ["human", "automation"]
    ax.set(xticks=[0, 1], yticks=[0, 1], xticklabels=lab, yticklabels=lab,
           xlabel="Прогноз", ylabel="Факт", title=title)


def figures_confusion(pred, sets, out):
    for fs in KEY_SETS:                      # Combined - main
        fig, ax = plt.subplots(2, 2, figsize=(8, 7))
        for i, sn in enumerate(SUBSETS):
            for j, m in enumerate(MODELS):
                d = subset_rows(pred[(pred.model == m) & (pred.feature_set == fs)], sn)
                plot_cm(ax[i, j], cm_counts(d), f"{m} | {sn}")
        fig.suptitle(f"{fs}: confusion matrix (% = частка рядка)")
        path = out / "fig_cm_combined.png" if fs == "Combined" else \
            out  / f"fig_cm_{fs.replace('/', '-')}.png"   # "Browser/JS" -> escape char replacement
        _save(fig, path)


def fig_metrics(main_t, out):
    mets = [("roc_auc", "ROC-AUC", "o"), ("pr_auc", "PR-AUC", "s")]
    y = np.arange(len(FS_ORDER))
    for sn in SUBSETS:
        fig, ax = plt.subplots(1, 2, figsize=(12, 5.5), sharey=True)
        for a, m in zip(ax, MODELS):
            t = main_t[(main_t.model == m) & (main_t.subset == sn)].set_index("feature_set").reindex(FS_ORDER)
            for c, lab, mk in mets:
                a.scatter(t[c], y, marker=mk, label=lab, zorder=3)
            a.axvline(t.prevalence.iloc[0], color="k", ls=":", lw=0.8, label="PR-AUC baseline")
            for sep in (5.5, 9.5):
                a.axhline(sep, color="grey", lw=0.5)
            a.set_yticks(y); a.set_yticklabels(FS_ORDER, fontsize=8); a.invert_yaxis()
            a.set(title=f"{m} ({sn})", xlabel="значення метрики")
            a.grid(alpha=0.3); a.legend(fontsize=7, loc="lower right")
        _save(fig, out / f"fig_metrics_compare{SUFFIX[sn]}.png")


def fig_lofo(pf, out):
    mets = [("roc_auc", "ROC-AUC"), ("test_recall", "Recall"),
            ("test_fpr", "FPR")]
    mk = dict(zip(KEY_SETS, ["o", "s", "^"]))
    for m in MODELS:
        d = pf[pf.model == m]
        order = d[d.feature_set == "Combined"].sort_values("roc_auc").family.tolist()
        y = np.arange(len(order))
        fig, ax = plt.subplots(1, 3, figsize=(12, 0.4 * len(order) + 2.5), sharey=True)
        for a, (c, lab) in zip(ax, mets):
            for fs in KEY_SETS:
                t = d[d.feature_set == fs].set_index("family").reindex(order)
                a.scatter(t[c], y, marker=mk[fs], label=fs, zorder=3)
            v = d[d.feature_set == "Combined"][c]
            a.axvline(v.mean(), color="grey", ls="--", lw=0.8)
            a.axvspan(v.mean() - v.std(), v.mean() + v.std(), color="grey", alpha=0.12)
            if c == "test_fpr":
                a.axvline(FPR_TARGET, color="red", ls=":", lw=0.8)
            a.set_title(lab); a.grid(alpha=0.3)
        ax[0].set_yticks(y); ax[0].set_yticklabels(order, fontsize=8)
        ax[0].legend(fontsize=7, loc="lower left")
        fig.suptitle(f"{m}: leave-one-family-out (пунктир/смуга: mean ± SD, Combined)")
        _save(fig, out / f"fig_lofo_{TAG[m]}.png")


# ------------------------------------------------------------------ tables, summaries
def load_predictions(out, df):
    """pred з cv_predictions.csv без перенавчання; row відновлюється з session_id."""
    pred = pd.read_csv(out / "cv_predictions.csv")
    if "row" not in pred:
        assert df["session_id"].is_unique
        pred["row"] = pred["session_id"].map(pd.Series(np.arange(len(df)), index=df["session_id"].to_numpy()))
        assert pred["row"].notna().all()
        pred["row"] = pred["row"].astype(int)
    first = pred[(pred.model == MODELS[0]) & (pred.feature_set == pred.feature_set.iloc[0])]
    fold_of = np.full(len(df), -1)
    fold_of[first.row.to_numpy()] = first.fold.to_numpy()
    assert (fold_of >= 0).all()
    return pred, fold_of


def results_summary(main_t):
    """roc_auc - pooled OOF; roc_auc_std - SD ROC-AUC по fold."""
    s = main_t.rename(columns={"roc_auc_fold_sd": "roc_auc_std",
                               "test_recall": "recall", "test_fpr": "fpr"})
    s = s.assign(_m=s.model.map(MODELS.index), _s=s.subset.map(SUBSETS.index),
                 _f=s.feature_set.map(FS_ORDER.index)).sort_values(["_m", "_s", "_f"])
    return s[["model", "subset", "feature_set", "roc_auc", "roc_auc_std", "pr_auc",
              "recall", "fpr", "fp", "prevalence"]]

VLAB = {"a>b": "підтв.", "a<b": "обернено", "inconclusive": "не підтв.", "n/a": "n/a"}

def _overall(vs):
    u = set(vs)
    if u == {"підтв."}: return "підтверджено"
    if u == {"не підтв."}: return "не підтверджено"
    if u == {"обернено"}: return "спростовано"
    return "залежить від моделі"


def hypotheses_summary(con, out):
    s = con.assign(contrast=con.a + " vs " + con.b)[
        ["hypothesis", "model", "subset", "contrast", "metric", "delta", "ci_low", "ci_high", "verdict"]]
    s.to_csv(out / "hypotheses_summary.csv", index=False)
    md = ["# Підсумок H1-H3 (a vs b; Δ = ROC-AUC(a) - ROC-AUC(b); 95% bootstrap-ДІ по групах)\n",
          "Вердикт моделі: `підтв.` - ДІ > 0; `не підтв.` - ДІ містить 0; `обернено` - ДІ < 0. "
          "Вердикт контрасту - за двома моделями. PR-AUC, recall/FPR - описові (results_summary.csv).\n"]
    for sn in SUBSETS:
        md += [f"\n## subset = {sn}\n",
               "| Hypothesis | Contrast | Logistic Regression | Random Forest | Verdict |",
               "|---|---|---|---|---|"]
        for (h, c), g in s[s.subset == sn].groupby(["hypothesis", "contrast"], sort=False):
            cells, vs = [], []
            for m in MODELS:
                r = g[g.model == m].iloc[0]
                v = VLAB[r.verdict]
                vs.append(v)
                cells.append(f"{r.delta:+.3f} [{r.ci_low:+.3f}; {r.ci_high:+.3f}] — {v}")
            md.append(f"| {h} | {c} | {cells[0]} | {cells[1]} | {_overall(vs)} |")
    (out / "hypotheses_summary.md").write_text("\n".join(md), encoding="utf-8")


def fold_table(pred):
    """Склад outer fold з OOF-прогнозів (дперевірка відсутності overlap груп - assert у run_cv)."""
    p = pred[(pred.model == MODELS[0]) & (pred.feature_set == pred.feature_set.iloc[0])]
    return p.groupby("fold").apply(lambda g: pd.Series({
        "n_human": int((g.y == 0).sum()), "n_nonhuman": int(g.y.sum()),
        "n_human_groups": g.loc[g.y == 0, "group"].nunique(),
        "n_families": g.loc[g.y == 1, "group"].nunique()})).reset_index()

def fig_threshold_metrics(main_t, out):
    """Recall and FPR at the threshold selected using training data."""
    for subset in SUBSETS:
        for model in MODELS:
            d = main_t[
                (main_t["subset"] == subset) &
                (main_t["model"] == model)
            ].copy()

            d["feature_set"] = pd.Categorical(
                d["feature_set"],
                categories=FS_ORDER,
                ordered=True,
            )
            d = d.sort_values("feature_set")

            x = np.arange(len(d))
            width = 0.38

            fig, ax = plt.subplots(figsize=(10, 5))

            ax.bar(
                x - width / 2,
                d["test_recall"],
                width,
                label="Recall",
            )
            ax.bar(
                x + width / 2,
                d["test_fpr"],
                width,
                label="FPR",
            )

            ax.set_xticks(x)
            ax.set_xticklabels(d["feature_set"], rotation=35, ha="right")
            ax.set_ylabel("Rate")
            ax.set_ylim(0, 1)
            ax.set_title(f"{model} — Recall and FPR ({subset})")
            ax.legend()

            fig.tight_layout()
            fig.savefig(
                out / f"threshold_metrics_{model}_{subset}.png",
                dpi=200,
            )
            plt.close(fig)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default="data/clean/features.csv")
    ap.add_argument("--feature-sets", default="data/clean/feature_sets.json")
    ap.add_argument("--out", default="data/analysis/models")
    ap.add_argument("--bootstrap", type=int, default=500)
    ap.add_argument("--from-predictions", action="store_true",
                help="не перенавчати CV: взяти out/cv_predictions.csv")
    ap.add_argument("--skip-lofo", action="store_true")
    args = ap.parse_args()
    warnings.filterwarnings("ignore")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "hypotheses.md").write_text(
        HYPOTHESES.format(date=dt.date.today().isoformat()), encoding="utf-8")

    # Ієрархія папок для графіків
    figures_dir = out / "figures"
    metrics_dir = figures_dir / "metrics"
    cm_dir = figures_dir / "cm"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    cm_dir.mkdir(parents=True, exist_ok=True)

    df, X, y, groups, is_browser, stratum, sets = load_data(args)
    (out / "run_config.json").write_text(json.dumps(
        {"feature_sets": sets, "seed": SEED, "n_splits": N_SPLITS, "inner_splits": INNER_SPLITS,
         "fpr_target": FPR_TARGET, "bootstrap_B": args.bootstrap,
         "bootstrap_B_rates": B_RATES}, indent=1, ensure_ascii=False),
        encoding="utf-8")

    if args.from_predictions:
        pred, fold_of = load_predictions(out, df)
    else:
        pred, fold_of = run_cv(X, y, groups, sets, {"browser": is_browser, "stratum": stratum}, out)
        pred["session_id"] = df["session_id"].to_numpy()[pred["row"].to_numpy()]
        pred.drop(columns="row").to_csv(out / "cv_predictions.csv", index=False)

    fold_table(pred).to_csv(out / "folds_summary.csv", index=False)
    main_t = results_main(pred, B_RATES)
    main_t.to_csv(out / "results_main.csv", index=False)
    results_summary(main_t).to_csv(out / "results_summary.csv", index=False)
    fig_threshold_metrics(main_t, out)
    con = contrasts(pred, args.bootstrap)
    con.to_csv(out / "contrasts.csv", index=False)
    hypotheses_summary(con, out)

    st = (pred[pred.feature_set.isin(KEY_SETS)]
          .groupby(["model", "feature_set", "stratum"], sort=False)
          .agg(n=("pred", "size"), flagged_rate=("pred", "mean")).reset_index())
    st["meaning"] = np.where(st.stratum.str.startswith("Human-"), "FPR", "recall")
    st.to_csv(out / "strata_key_sets.csv", index=False)

    for m in MODELS:
        figures_curves(pred, m, metrics_dir)
    figures_confusion(pred, sets, cm_dir)
    fig_metrics(main_t, metrics_dir)
    if not args.skip_lofo:
        pf, agg = run_lofo(X, y, groups, sets, fold_of)
        agg.to_csv(out / "lofo.csv", index=False)
        pf.to_csv(out / "lofo_by_family.csv", index=False)
    if (out / "lofo_by_family.csv").exists():
        fig_lofo(pd.read_csv(out / "lofo_by_family.csv"), figures_dir)

    show = main_t[main_t.model == "RandomForest"].pivot(
        index="feature_set", columns="subset", values=["roc_auc", "pr_auc", "test_fpr"])
    print("\n== RandomForest ==")
    print(show.round(3).to_string())
    print(f"\nГотово: {out.resolve()}")


if __name__ == "__main__":
    main()