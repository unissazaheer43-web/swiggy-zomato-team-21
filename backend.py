"""Backend data cleaning, analytics, ML modeling, and food delivery engine for ZestDrop."""

from __future__ import annotations

import io
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

BASE_DIR = Path(__file__).resolve().parent
SAMPLE_CSV_PATH = BASE_DIR / "sample_data.csv"

TARGET_ETA = "delivery_duration_min"
TARGET_COST = "delivery_cost_inr"

ALIASES = {
    "distance": "distance_km",
    "dist_km": "distance_km",
    "delivery_time": "delivery_duration_min",
    "delivery_time_min": "delivery_duration_min",
    "eta_min": "delivery_duration_min",
    "prep_time": "restaurant_prep_time_min",
    "prep_time_min": "restaurant_prep_time_min",
    "cost": "delivery_cost_inr",
    "delivery_cost": "delivery_cost_inr",
    "delivery_fee": "delivery_cost_inr",
    "rider_count": "rider_availability",
    "riders": "rider_availability",
    "type": "order_type",
}

ORDER_STAGES = [
    "Order Confirmed",
    "Kitchen Preparing",
    "Rider Assigned",
    "Out for Delivery",
    "Delivered",
]


def safe_float(val: Any, default: float = 0.0) -> float:
    """Convert value to a finite JSON-safe float."""
    try:
        num = float(val)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def df_to_json_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    """Convert a DataFrame to JSON-safe list of dicts (NaN/Inf -> None)."""
    clean = df.replace([np.inf, -np.inf], np.nan)
    records = clean.to_dict(orient="records")
    for row in records:
        for k, v in row.items():
            if pd.isna(v):
                row[k] = None
            elif isinstance(v, (np.integer,)):
                row[k] = int(v)
            elif isinstance(v, (np.floating, float)):
                row[k] = round(float(v), 3)
    return records


def generate_sample_dataframe(include_dirty: bool = True) -> pd.DataFrame:
    """Create a realistic synthetic delivery dataset with optional messy rows for cleaning demo."""
    rng = np.random.default_rng(42)
    n = 500
    hour = rng.integers(8, 24, n)
    dist = np.clip(rng.gamma(2.2, 2.0, n), 0.4, 18.0)
    prep = np.clip(rng.normal(18, 6, n), 4.0, 45.0)
    traffic = rng.choice(["Low", "Medium", "High"], n, p=[0.25, 0.50, 0.25])
    weather = rng.choice(["Clear", "Cloudy", "Rainy"], n, p=[0.50, 0.28, 0.22])
    order_type = rng.choice(["Regular", "Express"], n, p=[0.68, 0.32])
    riders = rng.integers(1, 9, n)

    te = pd.Series(traffic).map({"Low": 2.0, "Medium": 7.0, "High": 13.0}).to_numpy()
    we = pd.Series(weather).map({"Clear": 0.0, "Cloudy": 2.2, "Rainy": 6.5}).to_numpy()
    peak = np.where(((hour >= 12) & (hour <= 14)) | ((hour >= 19) & (hour <= 22)), 5.0, 0.0)
    dur = np.clip(
        8.0
        + dist * 3.9
        + prep * 0.72
        + te
        + we
        + peak
        - np.where(order_type == "Express", 3.5, 0.0)
        - riders * 0.45
        + rng.normal(0, 3.6, n),
        12.0,
        110.0,
    )
    cost = np.clip(
        24.0 + dist * 7.8 + te * 0.65 + we * 0.5 + np.where(order_type == "Express", 14.0, 0.0) + rng.normal(0, 4.5, n),
        20.0,
        240.0,
    )

    df = pd.DataFrame(
        {
            "order_id": [f"ORD{i + 1:04d}" for i in range(n)],
            "order_time": [f"{h:02d}:{m:02d}" for h, m in zip(hour, rng.integers(0, 60, n))],
            "order_type": order_type,
            "restaurant_prep_time_min": np.round(prep, 1),
            "distance_km": np.round(dist, 2),
            "rider_availability": riders,
            "traffic": traffic,
            "weather": weather,
            "delivery_duration_min": np.round(dur, 1),
            "delivery_cost_inr": np.round(cost, 2),
        }
    )

    if include_dirty:
        # Inject realistic data issues so the cleaning workflow visibly repairs them
        miss_idx_prep = rng.choice(n, size=8, replace=False)
        miss_idx_dist = rng.choice(n, size=6, replace=False)
        miss_idx_traffic = rng.choice(n, size=7, replace=False)
        miss_idx_weather = rng.choice(n, size=5, replace=False)
        df.loc[miss_idx_prep, "restaurant_prep_time_min"] = np.nan
        df.loc[miss_idx_dist, "distance_km"] = np.nan
        df.loc[miss_idx_traffic, "traffic"] = np.nan
        df.loc[miss_idx_weather, "weather"] = np.nan

        # Inject a few extreme outliers
        df.loc[15, "restaurant_prep_time_min"] = 78.0
        df.loc[42, "delivery_duration_min"] = 148.0
        df.loc[118, "delivery_cost_inr"] = 345.0

        # Append 8 exact duplicate rows
        dups = df.iloc[[3, 19, 55, 102, 145, 210, 290, 350]].copy()
        df = pd.concat([df, dups], ignore_index=True)

    return df


def ensure_sample_csv() -> Path:
    """Create sample_data.csv on disk if it does not already exist."""
    if not SAMPLE_CSV_PATH.exists():
        generate_sample_dataframe(include_dirty=True).to_csv(SAMPLE_CSV_PATH, index=False)
    return SAMPLE_CSV_PATH


def standardize_columns(data: pd.DataFrame) -> pd.DataFrame:
    """Normalize column names and apply known aliases."""
    out = data.copy()
    out.columns = [str(c).strip().lower().replace(" ", "_") for c in out.columns]
    rename_map = {k: v for k, v in ALIASES.items() if k in out.columns and v not in out.columns}
    out = out.rename(columns=rename_map)

    # Clean whitespace in string columns
    for col in out.select_dtypes(include=["object", "string"]).columns:
        out[col] = out[col].apply(lambda x: x.strip() if isinstance(x, str) else x)
        out[col] = out[col].replace({"": np.nan, "nan": np.nan, "None": np.nan, "NA": np.nan, "N/A": np.nan})

    if "order_id" not in out.columns:
        out.insert(0, "order_id", [f"ORD{i + 1:04d}" for i in range(len(out))])
    return out


def extract_time_features(df: pd.DataFrame) -> pd.DataFrame:
    """Derive numeric order_hour and peak_period from order_hour or order_time."""
    out = df.copy()
    if "order_hour" in out.columns:
        hour_num = pd.to_numeric(out["order_hour"], errors="coerce")
        if hour_num.isna().all():
            parsed = pd.to_datetime(out["order_hour"].astype(str), errors="coerce")
            hour_num = parsed.dt.hour
        out["order_hour"] = hour_num.clip(0, 23)
    elif "order_time" in out.columns:
        raw_time = out["order_time"].astype(str).str.strip()
        parsed = pd.to_datetime(raw_time, format="%H:%M", errors="coerce")
        missing = parsed.isna()
        if missing.any():
            parsed = parsed.fillna(pd.to_datetime(raw_time[missing], format="%H:%M:%S", errors="coerce"))
        still_missing = parsed.isna()
        if still_missing.any():
            parsed = parsed.fillna(pd.to_datetime(raw_time[still_missing], errors="coerce"))
        out["order_hour"] = parsed.dt.hour

    if "order_hour" in out.columns:
        is_peak = out["order_hour"].between(12, 14) | out["order_hour"].between(19, 22)
        out["peak_period"] = np.where(
            out["order_hour"].isna(),
            "Unknown",
            np.where(is_peak, "Peak", "Off-peak"),
        )
    return out


def clean_dataframe(
    raw_df: pd.DataFrame,
    remove_duplicates: bool = True,
    num_impute: str = "median",
    impute_cat: bool = True,
    outlier_action: str = "winsorize",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Run the full data cleaning workflow and return cleaned DataFrame + audit report."""
    standardized = standardize_columns(raw_df)
    raw_rows = len(standardized)
    raw_missing_total = int(standardized.isna().sum().sum())
    raw_duplicates = int(standardized.duplicated().sum())

    missing_before = {
        col: {"count": int(standardized[col].isna().sum()), "pct": round(float(standardized[col].isna().mean() * 100), 2)}
        for col in standardized.columns
    }

    cleaned = standardized.copy()
    if remove_duplicates:
        cleaned = cleaned.drop_duplicates().reset_index(drop=True)

    # Coerce numeric-looking object columns if mostly numeric (excluding IDs and order_time)
    for col in cleaned.columns:
        if col in {"order_id", "order_time"}:
            continue
        if cleaned[col].dtype == object:
            coerced = pd.to_numeric(cleaned[col], errors="coerce")
            if cleaned[col].notna().sum() > 0 and coerced.notna().sum() / max(cleaned[col].notna().sum(), 1) >= 0.85:
                cleaned[col] = coerced

    # IQR bounds calculated on pre-clipped numeric columns
    iqr_report: list[dict[str, Any]] = []
    iqr_bounds: dict[str, tuple[float, float]] = {}
    num_cols = cleaned.select_dtypes(include=np.number).columns.tolist()
    for col in num_cols:
        s = cleaned[col].dropna()
        if len(s) >= 4:
            q1 = float(s.quantile(0.25))
            q3 = float(s.quantile(0.75))
            iqr = q3 - q1
            low = q1 - 1.5 * iqr
            high = q3 + 1.5 * iqr
            iqr_bounds[col] = (low, high)
            outlier_count = int(((s < low) | (s > high)).sum())
            iqr_report.append(
                {
                    "column": col,
                    "q1": round(q1, 2),
                    "q3": round(q3, 2),
                    "lower_fence": round(low, 2),
                    "upper_fence": round(high, 2),
                    "outliers_detected": outlier_count,
                }
            )

    if num_impute in {"median", "mean"}:
        for col in cleaned.select_dtypes(include=np.number).columns:
            if cleaned[col].isna().any() and cleaned[col].notna().any():
                fill_val = cleaned[col].median() if num_impute == "median" else cleaned[col].mean()
                cleaned[col] = cleaned[col].fillna(fill_val)

    if impute_cat:
        for col in cleaned.select_dtypes(exclude=np.number).columns:
            if cleaned[col].isna().any():
                mode = cleaned[col].mode(dropna=True)
                cleaned[col] = cleaned[col].fillna(mode.iloc[0] if len(mode) else "Unknown")

    outliers_modified = 0
    if outlier_action == "winsorize":
        for col, (low, high) in iqr_bounds.items():
            if col in cleaned.columns and col != "order_hour":
                mask = (cleaned[col] < low) | (cleaned[col] > high)
                outliers_modified += int(mask.sum())
                cleaned[col] = cleaned[col].clip(lower=low, upper=high)
    elif outlier_action == "remove":
        mask = pd.Series(True, index=cleaned.index)
        for col, (low, high) in iqr_bounds.items():
            if col in cleaned.columns and col != "order_hour":
                col_vals = cleaned[col]
                mask &= col_vals.isna() | ((col_vals >= low) & (col_vals <= high))
        outliers_modified = int((~mask).sum())
        cleaned = cleaned.loc[mask].reset_index(drop=True)

    # Round floats nicely for presentation
    for col in cleaned.select_dtypes(include=["float64", "float32"]).columns:
        cleaned[col] = cleaned[col].round(2)

    cleaned = extract_time_features(cleaned)

    # Ensure derived order_hour has no NaNs if possible
    if "order_hour" in cleaned.columns and cleaned["order_hour"].isna().any():
        med_hr = cleaned["order_hour"].median()
        cleaned["order_hour"] = cleaned["order_hour"].fillna(19 if pd.isna(med_hr) else round(float(med_hr)))

    schema_summary = []
    for col in cleaned.columns:
        is_num = bool(pd.api.types.is_numeric_dtype(cleaned[col]))
        entry: dict[str, Any] = {
            "column": col,
            "kind": "numeric" if is_num else "categorical",
            "dtype": str(cleaned[col].dtype),
            "non_null": int(cleaned[col].notna().sum()),
            "missing_before": missing_before.get(col, {}).get("count", 0),
            "missing_after": int(cleaned[col].isna().sum()),
            "unique_count": int(cleaned[col].nunique(dropna=True)),
        }
        if is_num and cleaned[col].notna().any():
            entry["summary"] = {
                "min": round(safe_float(cleaned[col].min()), 2),
                "median": round(safe_float(cleaned[col].median()), 2),
                "mean": round(safe_float(cleaned[col].mean()), 2),
                "max": round(safe_float(cleaned[col].max()), 2),
            }
        else:
            vc = cleaned[col].astype(str).value_counts().head(5)
            entry["top_values"] = [{"label": str(k), "count": int(v)} for k, v in vc.items()]
        schema_summary.append(entry)

    report = {
        "raw_rows": raw_rows,
        "cleaned_rows": len(cleaned),
        "duplicates_removed": raw_rows - len(cleaned) if outlier_action != "remove" else raw_duplicates,
        "duplicates_detected": raw_duplicates,
        "missing_before": raw_missing_total,
        "missing_after": int(cleaned.isna().sum().sum()),
        "outliers_modified": outliers_modified,
        "outlier_action": outlier_action,
        "num_impute": num_impute,
        "impute_cat": impute_cat,
        "remove_duplicates": remove_duplicates,
        "iqr_report": iqr_report,
        "schema": schema_summary,
    }
    return cleaned, report


def _build_preprocessor(X: pd.DataFrame) -> ColumnTransformer:
    cat_cols = X.select_dtypes(exclude=np.number).columns.tolist()
    num_cols = X.select_dtypes(include=np.number).columns.tolist()
    transformers = []
    if num_cols:
        transformers.append(
            ("num", Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler())]), num_cols)
        )
    if cat_cols:
        transformers.append(
            (
                "cat",
                Pipeline([("imputer", SimpleImputer(strategy="most_frequent")), ("encoder", OneHotEncoder(handle_unknown="ignore"))]),
                cat_cols,
            )
        )
    return ColumnTransformer(transformers)


def _prepare_features(df: pd.DataFrame, excluded: list[str]) -> pd.DataFrame:
    work = extract_time_features(df)
    drop_cols = [c for c in ["order_id", "order_time", *excluded] if c in work.columns]
    return work.drop(columns=drop_cols, errors="ignore")


def train_ml_models(cleaned_df: pd.DataFrame) -> dict[str, Any]:
    """Train ETA and Cost ML pipelines on the cleaned dataset and return artifacts + metrics."""
    artifacts: dict[str, Any] = {
        "eta_available": False,
        "cost_available": False,
        "models": {},
        "comparison": [],
        "best_model": None,
        "feature_importance": [],
        "eval_points": [],
        "cost_model": None,
        "cost_metrics": None,
        "schema": None,
    }

    if TARGET_ETA not in cleaned_df.columns:
        return artifacts

    eta_df = cleaned_df.dropna(subset=[TARGET_ETA]).copy()
    if len(eta_df) < 20:
        return artifacts

    excluded = [TARGET_ETA]
    if TARGET_COST in eta_df.columns:
        excluded.append(TARGET_COST)

    X = _prepare_features(eta_df, excluded)
    y = eta_df[TARGET_ETA].astype(float)
    if X.shape[1] == 0:
        return artifacts

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    estimators = {
        "Random Forest": RandomForestRegressor(n_estimators=140, random_state=42, max_depth=10),
        "Gradient Boosting": GradientBoostingRegressor(n_estimators=120, random_state=42, max_depth=4, learning_rate=0.06),
        "Linear Regression": LinearRegression(),
    }

    comparison = []
    trained: dict[str, Pipeline] = {}
    best_preds = None
    best_mae = float("inf")
    best_name = "Random Forest"

    for name, est in estimators.items():
        pipe = Pipeline([("preprocess", _build_preprocessor(X_train)), ("model", est)])
        pipe.fit(X_train, y_train)
        preds = pipe.predict(X_test)
        mae = float(mean_absolute_error(y_test, preds))
        rmse = float(np.sqrt(mean_squared_error(y_test, preds)))
        r2 = float(r2_score(y_test, preds))
        trained[name] = pipe
        comparison.append(
            {
                "model": name,
                "mae": round(mae, 2),
                "rmse": round(rmse, 2),
                "r2": round(r2, 3),
                "test_records": int(len(y_test)),
            }
        )
        if mae < best_mae:
            best_mae = mae
            best_name = name
            best_preds = preds

    comparison.sort(key=lambda r: r["mae"])

    # Extract feature importances from Random Forest pipeline
    rf_pipe = trained["Random Forest"]
    prep: ColumnTransformer = rf_pipe.named_steps["preprocess"]
    rf_est: RandomForestRegressor = rf_pipe.named_steps["model"]
    feat_names = prep.get_feature_names_out()
    importances = [
        {"feature": str(fn).replace("num__", "").replace("cat__", ""), "importance": round(float(imp), 4)}
        for fn, imp in zip(feat_names, rf_est.feature_importances_)
    ]
    importances.sort(key=lambda r: r["importance"], reverse=True)

    eval_points = [
        {
            "actual": round(float(a), 2),
            "predicted": round(float(p), 2),
            "residual": round(float(a - p), 2),
        }
        for a, p in list(zip(y_test.to_numpy(), best_preds))[:120]
    ]

    num_cols = X.select_dtypes(include=np.number).columns.tolist()
    cat_cols = X.select_dtypes(exclude=np.number).columns.tolist()
    schema = {
        "columns": list(X.columns),
        "num_cols": num_cols,
        "cat_cols": cat_cols,
        "medians": {c: round(safe_float(X[c].median(), 0.0), 2) for c in num_cols},
        "mins": {c: round(safe_float(X[c].min(), 0.0), 2) for c in num_cols},
        "maxs": {c: round(safe_float(X[c].max(), 100.0), 2) for c in num_cols},
        "cat_options": {c: sorted([str(v) for v in X[c].dropna().unique()]) or ["Unknown"] for c in cat_cols},
        "modes": {c: (str(X[c].mode().iloc[0]) if not X[c].mode().empty else "Unknown") for c in cat_cols},
    }

    artifacts.update(
        {
            "eta_available": True,
            "models": trained,
            "comparison": comparison,
            "best_model": best_name,
            "feature_importance": importances[:12],
            "eval_points": eval_points,
            "schema": schema,
        }
    )

    # Train auxiliary delivery cost model
    if TARGET_COST in eta_df.columns:
        cost_df = cleaned_df.dropna(subset=[TARGET_COST]).copy()
        if len(cost_df) >= 20:
            Xc = _prepare_features(cost_df, [TARGET_ETA, TARGET_COST]).reindex(columns=schema["columns"])
            yc = cost_df[TARGET_COST].astype(float)
            Xc_tr, Xc_te, yc_tr, yc_te = train_test_split(Xc, yc, test_size=0.2, random_state=42)
            cost_pipe = Pipeline(
                [("preprocess", _build_preprocessor(Xc_tr)), ("model", RandomForestRegressor(n_estimators=120, random_state=42, max_depth=10))]
            )
            cost_pipe.fit(Xc_tr, yc_tr)
            c_pred = cost_pipe.predict(Xc_te)
            artifacts["cost_available"] = True
            artifacts["cost_model"] = cost_pipe
            artifacts["cost_metrics"] = {
                "mae": round(float(mean_absolute_error(yc_te, c_pred)), 2),
                "rmse": round(float(np.sqrt(mean_squared_error(yc_te, c_pred))), 2),
                "r2": round(float(r2_score(yc_te, c_pred)), 3),
            }

    return artifacts


def predict_delivery(artifacts: dict[str, Any], payload: dict[str, Any], model_name: str | None = None) -> dict[str, Any]:
    """Predict ETA (min) and Delivery Cost (INR) for a single scenario using trained ML pipelines."""
    if not artifacts.get("eta_available") or not artifacts.get("schema"):
        # Deterministic fallback if an uploaded CSV lacks target columns
        dist = safe_float(payload.get("distance_km"), 4.2)
        prep = safe_float(payload.get("restaurant_prep_time_min"), 18.0)
        traffic_map = {"Low": 2.0, "Medium": 7.0, "High": 13.0}
        weather_map = {"Clear": 0.0, "Cloudy": 2.2, "Rainy": 6.5}
        te = traffic_map.get(str(payload.get("traffic", "Medium")), 6.0)
        we = weather_map.get(str(payload.get("weather", "Clear")), 0.0)
        riders = safe_float(payload.get("rider_availability"), 4.0)
        is_express = str(payload.get("order_type", "Regular")) == "Express"
        eta = max(12.0, 8.0 + dist * 3.9 + prep * 0.72 + te + we - (3.5 if is_express else 0.0) - riders * 0.45)
        cost = max(20.0, 24.0 + dist * 7.8 + te * 0.65 + (14.0 if is_express else 0.0))
        return {
            "eta_min": round(eta, 1),
            "cost_inr": round(cost, 2),
            "model_used": "Heuristic Fallback",
            "express_eta_min": round(max(10.0, eta - 3.5), 1),
            "regular_eta_min": round(eta if not is_express else eta + 3.5, 1),
            "express_cost_inr": round(cost + (0.0 if is_express else 14.0), 2),
            "regular_cost_inr": round(cost if not is_express else max(20.0, cost - 14.0), 2),
        }

    schema = artifacts["schema"]
    chosen = model_name if model_name in artifacts["models"] else artifacts["best_model"]
    eta_pipe: Pipeline = artifacts["models"][chosen]

    row: dict[str, Any] = {}
    for col in schema["columns"]:
        if col in payload and payload[col] is not None:
            row[col] = payload[col]
        elif col in schema["num_cols"]:
            row[col] = schema["medians"].get(col, 0.0)
        else:
            row[col] = schema["modes"].get(col, "Unknown")

    if "order_hour" in row and "peak_period" in schema["columns"] and "peak_period" not in payload:
        hr = safe_float(row["order_hour"], 19.0)
        row["peak_period"] = "Peak" if (12 <= hr <= 14 or 19 <= hr <= 22) else "Off-peak"

    frame = pd.DataFrame([row], columns=schema["columns"])
    eta_val = max(8.0, float(eta_pipe.predict(frame)[0]))

    if artifacts.get("cost_available") and artifacts.get("cost_model") is not None:
        cost_val = max(15.0, float(artifacts["cost_model"].predict(frame)[0]))
    else:
        cost_val = max(20.0, 24.0 + safe_float(row.get("distance_km"), 4.0) * 7.8)

    result: dict[str, Any] = {
        "eta_min": round(eta_val, 1),
        "cost_inr": round(cost_val, 2),
        "model_used": chosen,
    }

    if "order_type" in schema["columns"]:
        opts = schema["cat_options"].get("order_type", [])
        if "Express" in opts and "Regular" in opts:
            reg_df = frame.copy()
            reg_df["order_type"] = "Regular"
            exp_df = frame.copy()
            exp_df["order_type"] = "Express"
            result["regular_eta_min"] = round(max(8.0, float(eta_pipe.predict(reg_df)[0])), 1)
            result["express_eta_min"] = round(max(8.0, float(eta_pipe.predict(exp_df)[0])), 1)
            if artifacts.get("cost_available") and artifacts.get("cost_model") is not None:
                result["regular_cost_inr"] = round(max(15.0, float(artifacts["cost_model"].predict(reg_df)[0])), 2)
                result["express_cost_inr"] = round(max(15.0, float(artifacts["cost_model"].predict(exp_df)[0])), 2)

    return result


def compute_analytics(cleaned_df: pd.DataFrame) -> dict[str, Any]:
    """Compute comprehensive analytics across ALL cleaned dataset components."""
    n = len(cleaned_df)
    kpis: dict[str, Any] = {
        "total_orders": n,
        "total_columns": int(len(cleaned_df.columns)),
        "avg_eta_min": round(safe_float(cleaned_df[TARGET_ETA].mean()), 1) if TARGET_ETA in cleaned_df else None,
        "median_eta_min": round(safe_float(cleaned_df[TARGET_ETA].median()), 1) if TARGET_ETA in cleaned_df else None,
        "p90_eta_min": round(safe_float(cleaned_df[TARGET_ETA].quantile(0.90)), 1) if TARGET_ETA in cleaned_df else None,
        "sla_under_45_pct": (
            round(float((cleaned_df[TARGET_ETA] <= 45).mean() * 100), 1)
            if TARGET_ETA in cleaned_df and n > 0
            else None
        ),
        "avg_distance_km": round(safe_float(cleaned_df["distance_km"].mean()), 2) if "distance_km" in cleaned_df else None,
        "avg_prep_min": (
            round(safe_float(cleaned_df["restaurant_prep_time_min"].mean()), 1)
            if "restaurant_prep_time_min" in cleaned_df
            else None
        ),
        "avg_cost_inr": round(safe_float(cleaned_df[TARGET_COST].mean()), 2) if TARGET_COST in cleaned_df else None,
        "avg_riders": (
            round(safe_float(cleaned_df["rider_availability"].mean()), 1)
            if "rider_availability" in cleaned_df
            else None
        ),
    }

    # Histograms for key numeric columns
    histograms: dict[str, Any] = {}
    for col in cleaned_df.select_dtypes(include=np.number).columns:
        s = cleaned_df[col].dropna()
        if len(s) >= 2:
            counts, edges = np.histogram(s, bins=min(14, max(5, int(s.nunique()))))
            histograms[col] = [
                {
                    "label": f"{edges[i]:.1f}-{edges[i + 1]:.1f}",
                    "mid": round(float((edges[i] + edges[i + 1]) / 2), 2),
                    "count": int(counts[i]),
                }
                for i in range(len(counts))
            ]

    # Group breakdowns for all categorical components
    breakdowns: dict[str, list[dict[str, Any]]] = {}
    cat_cols = [c for c in cleaned_df.select_dtypes(exclude=np.number).columns if c not in {"order_id", "order_time"}]
    for col in cat_cols:
        agg_spec: dict[str, tuple[str, str]] = {"orders": (col, "count")}
        if TARGET_ETA in cleaned_df.columns:
            agg_spec["avg_eta"] = (TARGET_ETA, "mean")
        if TARGET_COST in cleaned_df.columns:
            agg_spec["avg_cost"] = (TARGET_COST, "mean")
        if "distance_km" in cleaned_df.columns:
            agg_spec["avg_distance"] = ("distance_km", "mean")
        if "restaurant_prep_time_min" in cleaned_df.columns:
            agg_spec["avg_prep"] = ("restaurant_prep_time_min", "mean")

        grouped = cleaned_df.groupby(col, dropna=False).agg(**agg_spec).reset_index()
        rows = []
        for _, r in grouped.iterrows():
            item = {"category": str(r[col]), "orders": int(r["orders"])}
            for metric in ("avg_eta", "avg_cost", "avg_distance", "avg_prep"):
                if metric in grouped.columns:
                    item[metric] = round(safe_float(r[metric]), 2)
            rows.append(item)
        rows.sort(key=lambda x: x["orders"], reverse=True)
        breakdowns[col] = rows[:15]

    # Hourly trend (order_hour)
    hourly_trend: list[dict[str, Any]] = []
    if "order_hour" in cleaned_df.columns:
        agg_hr: dict[str, tuple[str, str]] = {"orders": ("order_hour", "count")}
        if TARGET_ETA in cleaned_df.columns:
            agg_hr["avg_eta"] = (TARGET_ETA, "mean")
        if TARGET_COST in cleaned_df.columns:
            agg_hr["avg_cost"] = (TARGET_COST, "mean")
        hr_df = cleaned_df.dropna(subset=["order_hour"]).groupby("order_hour").agg(**agg_hr).reset_index().sort_values("order_hour")
        for _, r in hr_df.iterrows():
            hourly_trend.append(
                {
                    "hour": int(r["order_hour"]),
                    "label": f"{int(r['order_hour']):02d}:00",
                    "orders": int(r["orders"]),
                    "avg_eta": round(safe_float(r["avg_eta"]), 1) if "avg_eta" in hr_df else None,
                    "avg_cost": round(safe_float(r["avg_cost"]), 1) if "avg_cost" in hr_df else None,
                }
            )

    # Rider availability trend
    rider_trend: list[dict[str, Any]] = []
    if "rider_availability" in cleaned_df.columns and TARGET_ETA in cleaned_df.columns:
        r_df = (
            cleaned_df.dropna(subset=["rider_availability", TARGET_ETA])
            .groupby("rider_availability")
            .agg(orders=("rider_availability", "count"), avg_eta=(TARGET_ETA, "mean"))
            .reset_index()
            .sort_values("rider_availability")
        )
        for _, r in r_df.iterrows():
            rider_trend.append(
                {
                    "riders": int(round(safe_float(r["rider_availability"]))),
                    "orders": int(r["orders"]),
                    "avg_eta": round(safe_float(r["avg_eta"]), 1),
                }
            )

    # Scatter sample (up to 250 points for clean fast rendering)
    scatter_cols = [c for c in ["order_id", "distance_km", "restaurant_prep_time_min", TARGET_ETA, TARGET_COST, "traffic", "weather", "order_type", "rider_availability", "peak_period"] if c in cleaned_df.columns]
    scatter_sample = df_to_json_records(cleaned_df[scatter_cols].head(250))

    # Numeric correlation matrix
    num_cols = cleaned_df.select_dtypes(include=np.number).columns.tolist()
    correlation: dict[str, Any] = {"columns": num_cols, "matrix": []}
    if len(num_cols) >= 2:
        corr_df = cleaned_df[num_cols].corr(numeric_only=True).fillna(0.0)
        correlation["matrix"] = [
            [round(float(corr_df.iloc[i, j]), 2) for j in range(len(num_cols))]
            for i in range(len(num_cols))
        ]

    # Filter options for interactive table & storefront
    filter_options = {
        col: sorted([str(v) for v in cleaned_df[col].dropna().unique()])
        for col in cat_cols
    }

    return {
        "kpis": kpis,
        "histograms": histograms,
        "breakdowns": breakdowns,
        "hourly_trend": hourly_trend,
        "rider_trend": rider_trend,
        "scatter_sample": scatter_sample,
        "correlation": correlation,
        "filter_options": filter_options,
        "numeric_columns": num_cols,
        "categorical_columns": cat_cols,
    }


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in km between two WGS84 coordinates."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def compute_delivery_distance_km(
    customer_lat: float,
    customer_lng: float,
    rest_lat: float,
    rest_lng: float,
) -> float:
    """Estimate road-routed delivery distance in km from customer pin to restaurant."""
    straight = haversine_km(customer_lat, customer_lng, rest_lat, rest_lng)
    # Typical urban street-network winding factor ~1.28x, clamped to dataset range
    return round(min(22.0, max(0.5, straight * 1.28)), 2)


def get_saved_locations() -> list[dict[str, Any]]:
    """Return curated delivery zones / saved addresses with coordinates."""
    return [
        {"id": "loc_indiranagar", "label": "Home • Indiranagar 100ft Rd", "zone": "Indiranagar", "address": "100 Feet Road, Indiranagar, Bengaluru", "lat": 12.9719, "lng": 77.6412},
        {"id": "loc_koramangala", "label": "Campus • Koramangala 4th Block", "zone": "Koramangala", "address": "80 Feet Road, Koramangala 4th Block, Bengaluru", "lat": 12.9352, "lng": 77.6245},
        {"id": "loc_mgroad", "label": "Work • MG Road / Church St", "zone": "MG Road", "address": "Church Street, MG Road, Bengaluru", "lat": 12.9756, "lng": 77.6066},
        {"id": "loc_hsr", "label": "HSRApt • HSR Layout Sector 2", "zone": "HSR Layout", "address": "27th Main Road, HSR Layout Sector 2, Bengaluru", "lat": 12.9121, "lng": 77.6446},
        {"id": "loc_jayanagar", "label": "South • Jayanagar 3rd Block", "zone": "Jayanagar", "address": "11th Main, Jayanagar 3rd Block, Bengaluru", "lat": 12.9308, "lng": 77.5838},
        {"id": "loc_sadashiva", "label": "North • Sadashivanagar", "zone": "Sadashivanagar", "address": "Sankey Tank Rd, Sadashivanagar, Bengaluru", "lat": 13.0068, "lng": 77.5813},
        {"id": "loc_whitefield", "label": "Tech Park • Whitefield ITPL", "zone": "Whitefield", "address": "ITPL Main Road, Whitefield, Bengaluru", "lat": 12.9855, "lng": 77.7363},
    ]


def get_restaurant_catalog() -> list[dict[str, Any]]:
    """Return curated original ZestDrop partner restaurants and menus."""
    return [
        {
            "id": "rst_saffron_bowl",
            "name": "Saffron & Ember Kitchen",
            "cuisine": "Biryani & Kebabs",
            "rating": 4.7,
            "reviews": "3.4k",
            "zone": "Indiranagar",
            "lat": 12.9784,
            "lng": 77.6408,
            "base_distance_km": 3.2,
            "base_prep_min": 19,
            "badge": "Bestseller",
            "accent": "#FF5A1F",
            "express_eligible": True,
            "veg_only": False,
            "menu": [
                {"id": "m1", "name": "Hyderabadi Dum Biryani", "price": 329, "veg": False, "tag": "Chef's Special", "desc": "Slow-cooked basmati rice, saffron, caramelized onions & mint raita."},
                {"id": "m2", "name": "Subz Zafrani Biryani", "price": 269, "veg": True, "tag": "Popular", "desc": "Garden vegetables, paneer cubes & aromatic whole spices."},
                {"id": "m3", "name": "Charcoal Chicken Tikka", "price": 289, "veg": False, "tag": "High Protein", "desc": "Smoky tandoori chicken skewers with mint-coriander chutney."},
            ],
        },
        {
            "id": "rst_green_bowl",
            "name": "Verdant Harvest Bowls",
            "cuisine": "Healthy Bowls",
            "rating": 4.8,
            "reviews": "2.1k",
            "zone": "Koramangala",
            "lat": 12.9345,
            "lng": 77.6192,
            "base_distance_km": 2.1,
            "base_prep_min": 12,
            "badge": "Fast Prep",
            "accent": "#10B981",
            "express_eligible": True,
            "veg_only": True,
            "menu": [
                {"id": "m4", "name": "Mediterranean Quinoa Power Bowl", "price": 279, "veg": True, "tag": "480 kcal", "desc": "Herb quinoa, roasted chickpeas, avocado, feta & lemon tahini."},
                {"id": "m5", "name": "Teriyaki Crispy Tofu Bowl", "price": 259, "veg": True, "tag": "Vegan", "desc": "Sesame-glazed tofu, edamame, pickled slaw over jasmine rice."},
                {"id": "m6", "name": "Cold-Pressed Valencia Citrus", "price": 129, "veg": True, "tag": "No Sugar", "desc": "Fresh cold-pressed orange, ginger & turmeric boost."},
            ],
        },
        {
            "id": "rst_brick_oven",
            "name": "Forno 900 Woodfire",
            "cuisine": "Artisan Pizza",
            "rating": 4.6,
            "reviews": "4.2k",
            "zone": "HSR Layout",
            "lat": 12.9116,
            "lng": 77.6389,
            "base_distance_km": 4.8,
            "base_prep_min": 21,
            "badge": "Wood-Fired",
            "accent": "#E11D48",
            "express_eligible": True,
            "veg_only": False,
            "menu": [
                {"id": "m7", "name": "Burrata & San Marzano Margherita", "price": 399, "veg": True, "tag": "Signature", "desc": "48-hour sourdough crust, creamy burrata & fresh basil."},
                {"id": "m8", "name": "Smoked Pepperoni & Hot Honey", "price": 449, "veg": False, "tag": "Spicy", "desc": "Crispy pepperoni cups, mozzarella & chili-infused honey drizzle."},
                {"id": "m9", "name": "Truffle Garlic Knots (6 pcs)", "price": 179, "veg": True, "tag": "Side", "desc": "Warm sourdough knots brushed with roasted garlic & herb butter."},
            ],
        },
        {
            "id": "rst_filter_kaapi",
            "name": "Madras Tiffin Atelier",
            "cuisine": "South Indian",
            "rating": 4.9,
            "reviews": "6.8k",
            "zone": "Jayanagar",
            "lat": 12.9299,
            "lng": 77.5848,
            "base_distance_km": 1.8,
            "base_prep_min": 10,
            "badge": "Top Rated",
            "accent": "#F59E0B",
            "express_eligible": True,
            "veg_only": True,
            "menu": [
                {"id": "m10", "name": "Ghee Podi Masala Dosa", "price": 159, "veg": True, "tag": "Crispy", "desc": "Golden roasted dosa layered with gunpowder podi & pure ghee."},
                {"id": "m11", "name": "Button Idli Sambar Dip", "price": 119, "veg": True, "tag": "Comfort", "desc": "Steamed mini idlis soaked in drumstick sambar & coconut chutney."},
                {"id": "m12", "name": "Kumbakonam Filter Coffee", "price": 79, "veg": True, "tag": "Fresh Brew", "desc": "Authentic brass-davara decoction coffee with frothed milk."},
            ],
        },
        {
            "id": "rst_smash_craft",
            "name": "Craft & Crumb Smashery",
            "cuisine": "Burgers & Wraps",
            "rating": 4.5,
            "reviews": "2.9k",
            "zone": "MG Road",
            "lat": 12.9746,
            "lng": 77.6095,
            "base_distance_km": 5.5,
            "base_prep_min": 16,
            "badge": "Late Night",
            "accent": "#6366F1",
            "express_eligible": True,
            "veg_only": False,
            "menu": [
                {"id": "m13", "name": "Double Oklahoma Smash Burger", "price": 299, "veg": False, "tag": "Bestseller", "desc": "Lacy seared patties, aged cheddar, caramelized onions & house sauce."},
                {"id": "m14", "name": "Crispy Truffle Mushroom Burger", "price": 259, "veg": True, "tag": "Veg Hit", "desc": "Panko portobello, swiss cheese & truffle aioli in brioche bun."},
                {"id": "m15", "name": "Peri-Peri Loaded Fries", "price": 149, "veg": True, "tag": "Crispy", "desc": "Skin-on fries tossed in spicy peri-peri dust & cheese sauce."},
            ],
        },
        {
            "id": "rst_velvet_scoop",
            "name": "Velvet Whisk Patisserie",
            "cuisine": "Desserts & Drinks",
            "rating": 4.8,
            "reviews": "1.9k",
            "zone": "Sadashivanagar",
            "lat": 13.0056,
            "lng": 77.5798,
            "base_distance_km": 2.7,
            "base_prep_min": 11,
            "badge": "Sweet Spot",
            "accent": "#EC4899",
            "express_eligible": True,
            "veg_only": True,
            "menu": [
                {"id": "m16", "name": "Belgian Dark Chocolate Tres Leches", "price": 219, "veg": True, "tag": "Rich", "desc": "70% Belgian cocoa sponge soaked in spiced three-milk glaze."},
                {"id": "m17", "name": "Biscoff Baked Cheesecake", "price": 249, "veg": True, "tag": "Must Try", "desc": "Velvety cream cheese tart topped with Lotus Biscoff spread."},
                {"id": "m18", "name": "Salted Caramel Cold Brew", "price": 169, "veg": True, "tag": "Chilled", "desc": "18-hour cold brew topped with salted caramel cream foam."},
            ],
        },
    ]


@dataclass
class PlatformState:
    """In-memory workspace state for ZestDrop website & ML backend."""

    dataset_name: str = "sample_data.csv"
    raw_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    cleaned_df: pd.DataFrame = field(default_factory=pd.DataFrame)
    cleaning_report: dict[str, Any] = field(default_factory=dict)
    analytics: dict[str, Any] = field(default_factory=dict)
    ml_artifacts: dict[str, Any] = field(default_factory=dict)
    orders: list[dict[str, Any]] = field(default_factory=list)

    def load_and_process(
        self,
        raw_df: pd.DataFrame,
        dataset_name: str,
        remove_duplicates: bool = True,
        num_impute: str = "median",
        impute_cat: bool = True,
        outlier_action: str = "winsorize",
    ) -> None:
        self.dataset_name = dataset_name
        self.raw_df = raw_df.copy()
        self.reclean(
            remove_duplicates=remove_duplicates,
            num_impute=num_impute,
            impute_cat=impute_cat,
            outlier_action=outlier_action,
        )

    def reclean(
        self,
        remove_duplicates: bool = True,
        num_impute: str = "median",
        impute_cat: bool = True,
        outlier_action: str = "winsorize",
    ) -> None:
        self.cleaned_df, self.cleaning_report = clean_dataframe(
            self.raw_df,
            remove_duplicates=remove_duplicates,
            num_impute=num_impute,
            impute_cat=impute_cat,
            outlier_action=outlier_action,
        )
        self.analytics = compute_analytics(self.cleaned_df)
        self.ml_artifacts = train_ml_models(self.cleaned_df)

    def create_order(self, order_req: dict[str, Any]) -> dict[str, Any]:
        """Create a live food delivery order, predict ETA/cost, and optionally log to cleaned dataset."""
        restaurants = {r["id"]: r for r in get_restaurant_catalog()}
        rst = restaurants.get(order_req.get("restaurant_id"), get_restaurant_catalog()[0])

        items = order_req.get("items", [])
        subtotal = sum(safe_float(it.get("price")) * int(it.get("qty", 1)) for it in items)
        discount = safe_float(order_req.get("discount_inr"), 0.0)

        customer_lat = safe_float(order_req.get("customer_lat"), 12.9719)
        customer_lng = safe_float(order_req.get("customer_lng"), 77.6412)
        computed_dist = compute_delivery_distance_km(customer_lat, customer_lng, rst["lat"], rst["lng"])
        distance_km = safe_float(order_req.get("distance_km"), computed_dist)
        prep_min = safe_float(order_req.get("restaurant_prep_time_min"), rst["base_prep_min"])
        traffic = str(order_req.get("traffic", "Medium"))
        weather = str(order_req.get("weather", "Clear"))
        order_type = str(order_req.get("order_type", "Regular"))
        riders = int(safe_float(order_req.get("rider_availability"), 4))
        hour = int(safe_float(order_req.get("order_hour"), datetime.now().hour))
        order_time = f"{hour:02d}:{datetime.now().minute:02d}"

        pred = predict_delivery(
            self.ml_artifacts,
            {
                "distance_km": distance_km,
                "restaurant_prep_time_min": prep_min,
                "traffic": traffic,
                "weather": weather,
                "order_type": order_type,
                "rider_availability": riders,
                "order_hour": hour,
            },
        )

        order_id = f"ZD{len(self.orders) + 1001}-{uuid.uuid4().hex[:4].upper()}"
        delivery_fee = pred["cost_inr"]
        total = max(0.0, round(subtotal - discount + delivery_fee, 2))

        order = {
            "order_id": order_id,
            "created_at": datetime.now().strftime("%H:%M:%S"),
            "order_time": order_time,
            "order_hour": hour,
            "peak_period": "Peak" if (12 <= hour <= 14 or 19 <= hour <= 22) else "Off-peak",
            "restaurant_id": rst["id"],
            "restaurant_name": rst["name"],
            "zone": rst["zone"],
            "customer_name": order_req.get("customer_name") or "Guest Diner",
            "delivery_address": order_req.get("delivery_address") or "12th Main, Indiranagar, Bengaluru",
            "customer_lat": round(customer_lat, 5),
            "customer_lng": round(customer_lng, 5),
            "restaurant_lat": rst["lat"],
            "restaurant_lng": rst["lng"],
            "items": items,
            "subtotal_inr": round(subtotal, 2),
            "discount_inr": round(discount, 2),
            "delivery_cost_inr": delivery_fee,
            "total_inr": total,
            "order_type": order_type,
            "distance_km": round(distance_km, 2),
            "restaurant_prep_time_min": round(prep_min, 1),
            "rider_availability": riders,
            "traffic": traffic,
            "weather": weather,
            "predicted_eta_min": pred["eta_min"],
            "model_used": pred["model_used"],
            "stage_index": 0,
            "stage": ORDER_STAGES[0],
            "rider_name": f"Arjun R. (Partner #{104 + len(self.orders)})",
        }
        self.orders.insert(0, order)
        return order


def create_initial_state() -> PlatformState:
    """Initialize PlatformState with sample_data.csv and a demo active order."""
    csv_path = ensure_sample_csv()
    raw_df = pd.read_csv(csv_path)
    state = PlatformState()
    state.load_and_process(raw_df, dataset_name="sample_data.csv")
    # Seed 1 active sample order so Live Order Tracker is immediately populated on first visit
    state.create_order(
        {
            "restaurant_id": "rst_saffron_bowl",
            "customer_name": "Aarav Mehta",
            "delivery_address": "100 Feet Road, Indiranagar",
            "items": [
                {"id": "m1", "name": "Hyderabadi Dum Biryani", "price": 329, "qty": 1},
                {"id": "m3", "name": "Charcoal Chicken Tikka", "price": 289, "qty": 1},
            ],
            "order_type": "Express",
            "distance_km": 3.2,
            "restaurant_prep_time_min": 19,
            "traffic": "Medium",
            "weather": "Clear",
            "rider_availability": 5,
            "order_hour": 20,
        }
    )
    state.orders[0]["stage_index"] = 2
    state.orders[0]["stage"] = ORDER_STAGES[2]
    return state

