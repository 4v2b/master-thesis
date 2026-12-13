# Базове правило (без машинного навчання)
import pandas as pd

df = pd.read_csv("./../data/clean/dataset_clean.csv")

def flag(col):
    return df[col].astype(str).str.lower().eq("true")

predicted = (~flag("JsExecuted")
             | flag("WebDriverDetected")
             | df["UserAgent"].fillna("").str.contains("headless", case=False))
actual = df["label"] != "human"

print(f"Recall={predicted[actual].mean():.1%}, FPR={predicted[~actual].mean():.1%}")