import hashlib
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from sklearn.compose import ColumnTransformer
from sklearn.decomposition import PCA
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import MinMaxScaler, OneHotEncoder, StandardScaler

st.set_page_config(
    page_title="Delivery Optimizer | Swiggy & Zomato",
    page_icon="🚴",
    layout="wide",
)

st.markdown(
    """
<style>
.block-container {padding-top:1.4rem; padding-bottom:2rem;}
.hero {background:linear-gradient(110deg,#151c3a,#273b70);padding:28px 30px;border-radius:18px;color:white;margin-bottom:18px;box-shadow:0 6px 20px rgba(0,0,0,0.18);}
.hero h1 {color:white;font-size:2.1rem;margin:0;}
.hero p {color:#dce5ff;margin:8px 0 0 0;}
.small-note {font-size:0.86rem;opacity:0.8;}
div[data-testid="stMetric"] {
    background:rgba(128, 128, 128, 0.08);
    border:1px solid rgba(128, 128, 128, 0.24);
    padding:14px 16px;
    border-radius:12px;
}
</style>
""",
    unsafe_allow_html=True,
)

st.markdown(
    """
<div class="hero">
  <h1>🚴 Delivery Time & Cost Optimizer</h1>
  <p>Swiggy / Zomato • Core Data Science Development, Exploratory Analysis &amp; ML Prediction</p>
</div>
""",
    unsafe_allow_html=True,
)

TARGET_ETA = "delivery_duration_min"
TARGET_COST = "delivery_cost_inr"
ALIASES = {
    "distance": "distance_km",
    "delivery_time": "delivery_duration_min",
    "delivery_time_min": "delivery_duration_min",
    "prep_time": "restaurant_prep_time_min",
    "prep_time_min": "restaurant_prep_time_min",
    "cost": "delivery_cost_inr",
    "delivery_cost": "delivery_cost_inr",
    "rider_count": "rider_availability",
}
DOWNSTREAM_STATE_KEYS = (
    "cleaned_data",
    "transformed_data",
    "eta_models",
    "eta_results",
    "eta_best_model",
    "eta_schema",
    "cost_model",
    "cost_metrics",
)


def make_demo_data() -> pd.DataFrame:
    """Generate a deterministic synthetic delivery dataset when sample_data.csv is absent."""
    rng = np.random.default_rng(42)
    n = 500
    hour = rng.integers(8, 24, n)
    dist = np.clip(rng.gamma(2.2, 2, n), 0.4, 18)
    prep = np.clip(rng.normal(18, 6, n), 4, 45)
    traffic = rng.choice(["Low", "Medium", "High"], n, p=[0.25, 0.5, 0.25])
    weather = rng.choice(["Clear", "Rainy", "Cloudy"], n)
    typ = rng.choice(["Regular", "Express"], n)
    riders = rng.integers(1, 8, n)
    te = pd.Series(traffic).map({"Low": 2, "Medium": 7, "High": 13}).to_numpy()
    we = pd.Series(weather).map({"Clear": 0, "Cloudy": 2, "Rainy": 6}).to_numpy()
    peak = np.where(((hour >= 12) & (hour <= 14)) | ((hour >= 19) & (hour <= 22)), 5, 0)
    dur = np.clip(
        8 + dist * 4 + prep * 0.72 + te + we + peak
        - np.where(typ == "Express", 3, 0) - riders * 0.45 + rng.normal(0, 4, n),
        12,
        110,
    )
    cost = (25 + dist * 8 + te * 0.6 + np.where(typ == "Express", 12, 0) + rng.normal(0, 5, n)).clip(20)
    return pd.DataFrame(
        {
            "order_id": [f"ORD{i + 1:04d}" for i in range(n)],
            "order_time": [f"{h:02d}:{m:02d}" for h, m in zip(hour, rng.integers(0, 60, n))],
            "order_type": typ,
            "restaurant_prep_time_min": prep.round(1),
            "distance_km": dist.round(2),
            "rider_availability": riders,
            "traffic": traffic,
            "weather": weather,
            "delivery_duration_min": dur.round(1),
            "delivery_cost_inr": cost.round(2),
        }
    )


@st.cache_data
def load_sample() -> pd.DataFrame:
    """Load sample_data.csv if available, otherwise fall back to synthetic demo data."""
    try:
        return pd.read_csv("sample_data.csv")
    except Exception:
        return make_demo_data()


def standardize_columns(data: pd.DataFrame) -> pd.DataFrame:
    """Normalize column headers and apply known column aliases."""
    data = data.copy()
    data.columns = [str(c).strip().lower().replace(" ", "_") for c in data.columns]
    rename_map = {k: v for k, v in ALIASES.items() if k in data.columns and v not in data.columns}
    return data.rename(columns=rename_map)


def extract_time_features(df: pd.DataFrame) -> pd.DataFrame:
    """Derive numeric order_hour and peak_period from order_hour or order_time columns."""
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
        missing_mask = parsed.isna()
        if missing_mask.any():
            parsed = parsed.fillna(pd.to_datetime(raw_time[missing_mask], format="%H:%M:%S", errors="coerce"))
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


def clear_state_keys(keys: tuple[str, ...]) -> None:
    """Remove derived session state keys when upstream data changes."""
    for key in keys:
        st.session_state.pop(key, None)


def compute_dataset_signature(label: str, df: pd.DataFrame) -> str:
    """Create a lightweight signature to detect dataset switches across reruns."""
    sample_bytes = df.head(20).to_csv(index=False).encode("utf-8", errors="ignore")
    digest = hashlib.md5(sample_bytes).hexdigest()[:10]
    return f"{label}:{df.shape}:{tuple(df.columns)}:{digest}"


def build_preprocessor(X: pd.DataFrame) -> tuple[ColumnTransformer, list[str], list[str]]:
    """Create a ColumnTransformer for numeric and categorical predictors."""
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
    return ColumnTransformer(transformers), num_cols, cat_cols


def get_model_registry() -> dict[str, object]:
    """Return candidate regression estimators for ETA and cost modeling."""
    return {
        "Random Forest": RandomForestRegressor(n_estimators=160, random_state=42, max_depth=10),
        "Gradient Boosting": GradientBoostingRegressor(n_estimators=140, random_state=42, max_depth=4, learning_rate=0.06),
        "Linear Regression": LinearRegression(),
    }


def evaluate_regression(y_true: pd.Series, y_pred: np.ndarray) -> tuple[float, float, float]:
    """Return MAE, RMSE, and R2 score."""
    return (
        float(mean_absolute_error(y_true, y_pred)),
        float(np.sqrt(mean_squared_error(y_true, y_pred))),
        float(r2_score(y_true, y_pred)),
    )


def prepare_model_features(df: pd.DataFrame, excluded_cols: list[str]) -> pd.DataFrame:
    """Prepare model feature matrix X with engineered time features and dropped targets/IDs."""
    work = extract_time_features(df)
    drop_cols = [c for c in ["order_id", "order_time", *excluded_cols] if c in work.columns]
    return work.drop(columns=drop_cols, errors="ignore")


with st.sidebar:
    st.header("📂 Dataset")
    upload = st.file_uploader("Upload your project CSV", type=["csv"])
    if upload is not None:
        try:
            raw = standardize_columns(pd.read_csv(upload))
            dataset_label = f"Uploaded: {upload.name}"
        except Exception as exc:
            st.error(f"Could not read CSV: {exc}")
            raw = load_sample()
            dataset_label = "Synthetic demo dataset"
    else:
        raw = load_sample()
        dataset_label = "Synthetic demo dataset"

    st.success(dataset_label)
    st.caption("The included sample data is synthetic and is only for demonstrating the workflow.")
    st.download_button(
        "⬇️ Download sample CSV",
        load_sample().to_csv(index=False).encode("utf-8"),
        file_name="sample_delivery_data.csv",
        mime="text/csv",
    )
    st.divider()
    st.markdown("**Expected useful columns**")
    st.caption(
        "distance_km, restaurant_prep_time_min, delivery_duration_min, order_time, "
        "traffic, weather, order_type, rider_availability, delivery_cost_inr"
    )

raw = standardize_columns(raw)
if "order_id" not in raw.columns:
    raw.insert(0, "order_id", [f"ROW{i + 1:04d}" for i in range(len(raw))])

current_sig = compute_dataset_signature(dataset_label, raw)
if st.session_state.get("dataset_signature") != current_sig:
    clear_state_keys(DOWNSTREAM_STATE_KEYS)
    st.session_state["dataset_signature"] = current_sig

if TARGET_ETA not in raw.columns:
    st.warning(
        "Your file does not contain a delivery-duration target. Upload a CSV with a column such as "
        "`delivery_duration_min` or `delivery_time_min` to enable ETA modelling."
    )

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Total records", f"{len(raw):,}")
c2.metric("Total columns", f"{len(raw.columns):,}")
c3.metric("Missing cells", f"{int(raw.isna().sum().sum()):,}")
c4.metric("Duplicate rows", f"{int(raw.duplicated().sum()):,}")
if TARGET_ETA in raw.columns and raw[TARGET_ETA].notna().any():
    c5.metric("Avg ETA", f"{raw[TARGET_ETA].mean():.1f} min")
else:
    c5.metric("Avg ETA", "N/A")

tabs = st.tabs(
    [
        "🏠 Overview",
        "📊 EDA",
        "🧹 Data Cleaning",
        "⚙️ Transformation",
        "🎯 Feature Selection & PCA",
        "🤖 ETA & Cost Prediction",
    ]
)

with tabs[0]:
    st.subheader("Project overview")
    st.write(
        "This prototype follows the end-to-end data science workflow: explore the delivery dataset, "
        "clean data-quality issues, engineer & scale features, analyze feature importance and PCA, "
        "and compare regression models for ETA and delivery cost optimization."
    )
    st.info("Workflow: Explore → Clean → Transform → Select & Reduce → Compare & Predict")
    left, right = st.columns([1.25, 1])
    with left:
        st.markdown("**Dataset preview**")
        st.dataframe(raw.head(12), width="stretch")
    with right:
        st.markdown("**Column schema & health**")
        schema_df = pd.DataFrame(
            {
                "Column": raw.columns,
                "Type": [str(t) for t in raw.dtypes],
                "Non-null": [int(raw[c].notna().sum()) for c in raw.columns],
                "Missing": [int(raw[c].isna().sum()) for c in raw.columns],
                "Unique": [int(raw[c].nunique(dropna=True)) for c in raw.columns],
            }
        )
        st.dataframe(schema_df, width="stretch", hide_index=True)
    st.caption(
        "Important: Demo figures come from synthetic sample data. Replace it with your actual project dataset before reporting real findings."
    )

with tabs[1]:
    st.subheader("1. Exploratory Data Analysis")
    eda_df = extract_time_features(st.session_state.get("cleaned_data", raw))
    numeric = eda_df.select_dtypes(include=np.number).columns.tolist()
    categorical = [c for c in eda_df.select_dtypes(exclude=np.number).columns if c not in ["order_id", "order_time"]]

    if not numeric:
        st.warning("No numeric columns found in this dataset.")
    else:
        default_idx = numeric.index(TARGET_ETA) if TARGET_ETA in numeric else 0
        selected_num = st.selectbox("Choose a numeric variable", numeric, index=default_idx)
        a, b = st.columns(2)
        with a:
            st.markdown("**Distribution**")
            fig = px.histogram(eda_df, x=selected_num, nbins=25, marginal="box", title=f"Distribution of {selected_num}")
            st.plotly_chart(fig, width="stretch")
        with b:
            st.markdown("**Summary statistics**")
            st.dataframe(eda_df[selected_num].describe().to_frame("Value"), width="stretch")

        st.markdown("**Relationship between two variables**")
        candidates = [c for c in numeric if c != selected_num]
        if candidates:
            sc1, sc2 = st.columns([2, 1])
            with sc1:
                xvar = st.selectbox("Compare against", candidates, index=0)
            with sc2:
                color_opts = ["None"] + categorical
                default_color = color_opts.index("traffic") if "traffic" in color_opts else 0
                color_by = st.selectbox("Color points by", color_opts, index=default_color)
            fig2 = px.scatter(
                eda_df,
                x=xvar,
                y=selected_num,
                color=None if color_by == "None" else color_by,
                hover_data=["order_id"] if "order_id" in eda_df.columns else None,
                title=f"{xvar} vs {selected_num}",
            )
            st.plotly_chart(fig2, width="stretch")

        if len(numeric) >= 2:
            st.markdown("**Correlation heatmap**")
            corr = eda_df[numeric].corr(numeric_only=True)
            fig3 = px.imshow(
                corr,
                text_auto=".2f",
                color_continuous_scale="RdBu_r",
                zmin=-1,
                zmax=1,
                title="Numeric feature correlation",
            )
            st.plotly_chart(fig3, width="stretch")

    if categorical and numeric:
        st.markdown("**Category impact analysis**")
        ca, cb = st.columns(2)
        with ca:
            cat_choice = st.selectbox("Group by category", categorical, index=0)
        with cb:
            metric_choice = st.selectbox(
                "Target metric",
                numeric,
                index=numeric.index(TARGET_ETA) if TARGET_ETA in numeric else 0,
                key="eda_cat_metric",
            )
        fig4 = px.box(
            eda_df,
            x=cat_choice,
            y=metric_choice,
            color=cat_choice,
            title=f"{metric_choice} across {cat_choice}",
        )
        st.plotly_chart(fig4, width="stretch")

    if "order_hour" in eda_df.columns and TARGET_ETA in eda_df.columns:
        hourly = (
            eda_df.dropna(subset=["order_hour", TARGET_ETA])
            .groupby("order_hour", as_index=False)
            .agg(avg_eta=(TARGET_ETA, "mean"), orders=(TARGET_ETA, "count"))
            .sort_values("order_hour")
        )
        if not hourly.empty:
            st.markdown("**Hourly delivery pattern**")
            fig_hr = px.line(
                hourly,
                x="order_hour",
                y="avg_eta",
                markers=True,
                hover_data=["orders"],
                title="Average delivery duration by hour of day",
            )
            fig_hr.update_xaxes(dtick=1)
            st.plotly_chart(fig_hr, width="stretch")

with tabs[2]:
    st.subheader("2. Data Cleansing & Imputation")
    st.write(
        "Review data issues before applying corrections. Outliers are flagged using the IQR rule so you can "
        "either inspect them or choose to cap/remove them."
    )
    miss = raw.isna().sum().rename("Missing values").to_frame()
    miss["Missing %"] = (miss["Missing values"] / max(len(raw), 1) * 100).round(2)
    st.markdown("**Missing-value report**")
    st.dataframe(miss, width="stretch")

    dups = int(raw.duplicated().sum())
    st.metric("Duplicate rows detected", dups)

    st.markdown("**Numeric outlier review (IQR rule)**")
    num_cols = raw.select_dtypes(include=np.number).columns.tolist()
    out_rows = []
    iqr_bounds: dict[str, tuple[float, float]] = {}
    for col in num_cols:
        s = raw[col].dropna()
        if len(s):
            q1, q3 = s.quantile(0.25), s.quantile(0.75)
            iqr = q3 - q1
            low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            iqr_bounds[col] = (float(low), float(high))
            out_rows.append(
                {
                    "Column": col,
                    "Lower fence": round(low, 2),
                    "Upper fence": round(high, 2),
                    "Potential outliers": int(((s < low) | (s > high)).sum()),
                }
            )
    if out_rows:
        st.dataframe(pd.DataFrame(out_rows), width="stretch", hide_index=True)
    st.caption("IQR flags are investigation prompts by default. A long delivery may reflect a genuine peak-hour or rain delay.")

    st.markdown("**Apply cleaning options**")
    remove_duplicates = st.checkbox("Remove exact duplicate rows", value=True)
    num_impute_strategy = st.radio(
        "Numeric missing-value strategy",
        ["Median", "Mean", "Leave unchanged"],
        horizontal=True,
    )
    impute_cat = st.checkbox("Fill missing categorical values with most frequent category (or Unknown)", value=True)
    outlier_action = st.radio(
        "Outlier handling",
        ["Keep all (investigation only)", "Cap at IQR fences (Winsorize)", "Remove IQR outliers"],
        horizontal=True,
    )

    if st.button("Apply cleaning", type="primary"):
        cleaned = raw.copy()
        before_missing = int(cleaned.isna().sum().sum())
        before_rows = len(cleaned)
        if remove_duplicates:
            cleaned = cleaned.drop_duplicates()

        if num_impute_strategy != "Leave unchanged":
            for col in cleaned.select_dtypes(include=np.number).columns:
                if cleaned[col].isna().any() and cleaned[col].notna().any():
                    fill_val = cleaned[col].median() if num_impute_strategy == "Median" else cleaned[col].mean()
                    cleaned[col] = cleaned[col].fillna(fill_val)

        if impute_cat:
            for col in cleaned.select_dtypes(exclude=np.number).columns:
                if cleaned[col].isna().any():
                    mode = cleaned[col].mode(dropna=True)
                    cleaned[col] = cleaned[col].fillna(mode.iloc[0] if len(mode) else "Unknown")

        if outlier_action == "Cap at IQR fences (Winsorize)":
            for col, (low, high) in iqr_bounds.items():
                if col in cleaned.columns:
                    cleaned[col] = cleaned[col].clip(lower=low, upper=high)
        elif outlier_action == "Remove IQR outliers":
            mask = pd.Series(True, index=cleaned.index)
            for col, (low, high) in iqr_bounds.items():
                if col in cleaned.columns:
                    col_vals = cleaned[col]
                    mask &= col_vals.isna() | ((col_vals >= low) & (col_vals <= high))
            cleaned = cleaned.loc[mask].copy()

        st.session_state["cleaned_data"] = cleaned
        clear_state_keys(("transformed_data", "eta_models", "eta_results", "eta_best_model", "eta_schema", "cost_model", "cost_metrics"))
        st.success(
            f"Cleaning applied. Rows: {before_rows} → {len(cleaned)}; "
            f"missing cells filled: {before_missing - int(cleaned.isna().sum().sum())}."
        )

    if "cleaned_data" in st.session_state:
        st.markdown("**Cleaned dataset preview**")
        st.dataframe(st.session_state["cleaned_data"].head(15), width="stretch")
        st.download_button(
            "⬇️ Download cleaned CSV",
            st.session_state["cleaned_data"].to_csv(index=False).encode("utf-8"),
            "cleaned_delivery_data.csv",
            "text/csv",
        )

with tabs[3]:
    st.subheader("3. Feature Transformation & Scaling")
    source = extract_time_features(st.session_state.get("cleaned_data", raw))
    st.caption("Uses the cleaned dataset if you have applied cleaning; otherwise uses the uploaded/demo data.")

    numeric_cols = source.select_dtypes(include=np.number).columns.tolist()
    categorical_cols = [c for c in source.select_dtypes(exclude=np.number).columns if c not in ["order_id", "order_time"]]

    st.write("Extracts `order_hour` and `peak_period` when `order_time` or `order_hour` is available.")
    st.markdown("**Categorical columns available for one-hot encoding**")
    st.write(categorical_cols if categorical_cols else "No categorical columns detected.")

    scale_choice = st.radio(
        "Choose numerical scaling",
        ["Standardization (mean 0, standard deviation 1)", "Normalization (range 0 to 1)"],
        horizontal=False,
    )
    exclude_targets = st.checkbox("Exclude target columns (delivery_duration_min, delivery_cost_inr) from scaling", value=True)

    if st.button("Run transformation", type="primary"):
        transformed = source.copy()
        if categorical_cols:
            encoded = pd.get_dummies(transformed[categorical_cols], prefix=categorical_cols, dtype=int)
            transformed = pd.concat([transformed.drop(columns=categorical_cols), encoded], axis=1)

        scaler = StandardScaler() if scale_choice.startswith("Standardization") else MinMaxScaler()
        excluded_from_scale = {"order_id"}
        if exclude_targets:
            excluded_from_scale.update({TARGET_ETA, TARGET_COST})
        scale_cols = [c for c in numeric_cols if c not in excluded_from_scale and transformed[c].notna().any()]
        if scale_cols:
            transformed[scale_cols] = transformed[scale_cols].fillna(transformed[scale_cols].median())
            transformed[scale_cols] = scaler.fit_transform(transformed[scale_cols])

        st.session_state["transformed_data"] = transformed
        st.success(
            f"Transformation complete: {len(categorical_cols)} categorical columns encoded; "
            f"{len(scale_cols)} numeric columns scaled."
        )

    if "transformed_data" in st.session_state:
        st.dataframe(st.session_state["transformed_data"].head(15), width="stretch")
        st.download_button(
            "⬇️ Download transformed CSV",
            st.session_state["transformed_data"].to_csv(index=False).encode("utf-8"),
            "transformed_delivery_data.csv",
            "text/csv",
        )

with tabs[4]:
    st.subheader("4. Feature Selection & Dimensionality Reduction")
    work = extract_time_features(st.session_state.get("cleaned_data", raw))
    if TARGET_ETA not in work.columns:
        st.warning("Feature selection needs a delivery-duration target column.")
    else:
        work = work.dropna(subset=[TARGET_ETA])
        available_predictors = [c for c in work.columns if c not in ["order_id", "order_time", TARGET_ETA]]
        default_predictors = [c for c in available_predictors if c != TARGET_COST] or available_predictors
        selected_predictors = st.multiselect(
            "Select input predictors (delivery_cost_inr is excluded by default to avoid target leakage)",
            available_predictors,
            default=default_predictors,
        )

        if not selected_predictors:
            st.warning("Select at least one predictor column.")
        else:
            X = pd.get_dummies(work[selected_predictors], drop_first=False, dtype=float)
            X = X.replace([np.inf, -np.inf], np.nan)
            X = X.fillna(X.median(numeric_only=True)).fillna(0.0)
            y = work[TARGET_ETA]

            if X.shape[1] == 0 or len(X) < 5:
                st.warning("Not enough usable predictor columns or rows.")
            else:
                try:
                    rf = RandomForestRegressor(n_estimators=120, random_state=42, max_depth=8)
                    rf.fit(X, y)
                    importance = pd.DataFrame(
                        {"Feature": X.columns, "Importance": rf.feature_importances_}
                    ).sort_values("Importance", ascending=False)

                    st.markdown("**Feature importance (Random Forest)**")
                    st.plotly_chart(
                        px.bar(
                            importance.head(12),
                            x="Importance",
                            y="Feature",
                            orientation="h",
                            title="Most influential input features",
                        ),
                        width="stretch",
                    )
                    st.dataframe(importance, width="stretch", hide_index=True)

                    st.markdown("**PCA – Principal Component Analysis**")
                    X_scaled = StandardScaler().fit_transform(X)
                    max_comp = max(1, min(X.shape[1], X.shape[0], 8))
                    pca = PCA(n_components=max_comp, random_state=42)
                    pcs = pca.fit_transform(X_scaled)
                    variance = pd.DataFrame(
                        {
                            "Component": [f"PC{i + 1}" for i in range(max_comp)],
                            "Explained variance": pca.explained_variance_ratio_,
                            "Cumulative variance": np.cumsum(pca.explained_variance_ratio_),
                        }
                    )
                    p1, p2 = st.columns([1, 1.2])
                    with p1:
                        st.dataframe(variance, width="stretch", hide_index=True)
                        st.metric(
                            "Variance retained by displayed components",
                            f"{np.cumsum(pca.explained_variance_ratio_)[-1] * 100:.1f}%",
                        )
                    with p2:
                        figp = px.bar(variance, x="Component", y="Explained variance", title="PCA explained variance by component")
                        st.plotly_chart(figp, width="stretch")

                    if max_comp >= 2:
                        pca_df = pd.DataFrame({"PC1": pcs[:, 0], "PC2": pcs[:, 1], TARGET_ETA: y.to_numpy()})
                        if "traffic" in work.columns:
                            pca_df["traffic"] = work["traffic"].to_numpy()
                        color_col = "traffic" if "traffic" in pca_df.columns else TARGET_ETA
                        st.markdown("**2D PCA projection (PC1 vs PC2)**")
                        st.plotly_chart(
                            px.scatter(
                                pca_df,
                                x="PC1",
                                y="PC2",
                                color=color_col,
                                hover_data=[TARGET_ETA],
                                title=f"Orders projected onto first 2 principal components (colored by {color_col})",
                            ),
                            width="stretch",
                        )
                        loadings = pd.DataFrame(
                            pca.components_[:2].T,
                            index=X.columns,
                            columns=["PC1 loading", "PC2 loading"],
                        ).reset_index(names="Feature")
                        loadings["Max |loading|"] = loadings[["PC1 loading", "PC2 loading"]].abs().max(axis=1)
                        st.markdown("**Top feature loadings (PC1 & PC2)**")
                        st.dataframe(
                            loadings.sort_values("Max |loading|", ascending=False).drop(columns=["Max |loading|"]).head(10),
                            width="stretch",
                            hide_index=True,
                        )
                except Exception as exc:
                    st.error(f"Could not run feature selection/PCA: {exc}")

with tabs[5]:
    st.subheader("🤖 ETA & Delivery Cost Prediction")
    st.write(
        "Train and compare multiple regression models on a held-out test split, inspect actual vs. predicted accuracy, "
        "and test live delivery predictions."
    )
    model_data = st.session_state.get("cleaned_data", raw).copy()

    if TARGET_ETA not in model_data.columns:
        st.warning("ETA prediction requires a delivery-duration target column.")
    elif len(model_data.dropna(subset=[TARGET_ETA])) < 20:
        st.warning("At least 20 rows with known delivery duration are recommended for a demonstration model.")
    else:
        model_data = model_data.dropna(subset=[TARGET_ETA])
        exclude_from_eta = [TARGET_ETA]
        include_cost_as_feature = False
        if TARGET_COST in model_data.columns:
            include_cost_as_feature = st.checkbox(
                "Include delivery_cost_inr as an ETA predictor (unchecked by default to avoid leakage)",
                value=False,
            )
            if not include_cost_as_feature:
                exclude_from_eta.append(TARGET_COST)

        X = prepare_model_features(model_data, exclude_from_eta)
        y = model_data[TARGET_ETA]

        if X.shape[1] == 0:
            st.warning("No predictor columns available.")
        else:
            test_size = st.slider("Test data percentage", 10, 40, 20, 5)
            if st.button("Train and compare ETA models", type="primary"):
                try:
                    X_train, X_test, y_train, y_test = train_test_split(
                        X, y, test_size=test_size / 100, random_state=42
                    )
                    trained_models: dict[str, Pipeline] = {}
                    rows = []
                    predictions_by_model: dict[str, np.ndarray] = {}
                    for name, estimator in get_model_registry().items():
                        prep, num_cols, cat_cols = build_preprocessor(X_train)
                        pipe = Pipeline([("preprocess", prep), ("model", estimator)])
                        pipe.fit(X_train, y_train)
                        pred = pipe.predict(X_test)
                        mae, rmse, r2 = evaluate_regression(y_test, pred)
                        trained_models[name] = pipe
                        predictions_by_model[name] = pred
                        rows.append(
                            {
                                "Model": name,
                                "MAE (min)": round(mae, 2),
                                "RMSE (min)": round(rmse, 2),
                                "R² score": round(r2, 3),
                                "Test records": len(y_test),
                            }
                        )

                    results_df = pd.DataFrame(rows).sort_values("MAE (min)").reset_index(drop=True)
                    best_name = str(results_df.loc[0, "Model"])

                    st.session_state["eta_models"] = trained_models
                    st.session_state["eta_results"] = results_df
                    st.session_state["eta_best_model"] = best_name
                    st.session_state["eta_eval_df"] = pd.DataFrame(
                        {"Actual": y_test.to_numpy(), **{f"Pred_{k}": v for k, v in predictions_by_model.items()}}
                    )
                    st.session_state["eta_schema"] = {
                        "columns": list(X.columns),
                        "num_cols": X.select_dtypes(include=np.number).columns.tolist(),
                        "cat_cols": X.select_dtypes(exclude=np.number).columns.tolist(),
                        "medians": {
                            c: (0.0 if pd.isna(v) else float(v))
                            for c, v in X.median(numeric_only=True).to_dict().items()
                        },
                        "cat_options": {
                            c: sorted([str(v) for v in X[c].dropna().unique()]) or ["Unknown"]
                            for c in X.select_dtypes(exclude=np.number).columns
                        },
                        "modes": {
                            c: (str(X[c].mode().iloc[0]) if not X[c].mode().empty else "Unknown")
                            for c in X.select_dtypes(exclude=np.number).columns
                        },
                    }

                    # Optional auxiliary delivery cost model using the same input features
                    if TARGET_COST in model_data.columns and not include_cost_as_feature:
                        cost_df = model_data.dropna(subset=[TARGET_COST])
                        if len(cost_df) >= 20:
                            Xc = prepare_model_features(cost_df, [TARGET_ETA, TARGET_COST])
                            yc = cost_df[TARGET_COST]
                            Xc = Xc.reindex(columns=st.session_state["eta_schema"]["columns"])
                            Xc_tr, Xc_te, yc_tr, yc_te = train_test_split(
                                Xc, yc, test_size=test_size / 100, random_state=42
                            )
                            c_prep, _, _ = build_preprocessor(Xc_tr)
                            cost_pipe = Pipeline(
                                [("preprocess", c_prep), ("model", RandomForestRegressor(n_estimators=140, random_state=42, max_depth=10))]
                            )
                            cost_pipe.fit(Xc_tr, yc_tr)
                            c_mae, c_rmse, c_r2 = evaluate_regression(yc_te, cost_pipe.predict(Xc_te))
                            st.session_state["cost_model"] = cost_pipe
                            st.session_state["cost_metrics"] = (c_mae, c_rmse, c_r2)

                    st.success(f"Models trained successfully. Best MAE on test split: {best_name}.")
                except Exception as exc:
                    st.error(f"Model training failed: {exc}")

            if "eta_results" in st.session_state and "eta_schema" in st.session_state:
                results_df = st.session_state["eta_results"]
                st.markdown("**Model comparison (held-out test set)**")
                st.dataframe(results_df, width="stretch", hide_index=True)

                model_names = list(st.session_state["eta_models"].keys())
                default_model_idx = (
                    model_names.index(st.session_state["eta_best_model"])
                    if st.session_state.get("eta_best_model") in model_names
                    else 0
                )
                chosen_model = st.selectbox("Select model for diagnostics & live prediction", model_names, index=default_model_idx)

                sel_row = results_df[results_df["Model"] == chosen_model].iloc[0]
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("MAE", f"{sel_row['MAE (min)']:.2f} min")
                m2.metric("RMSE", f"{sel_row['RMSE (min)']:.2f} min")
                m3.metric("R² score", f"{sel_row['R² score']:.3f}")
                m4.metric("Test records", int(sel_row["Test records"]))

                eval_df = st.session_state["eta_eval_df"]
                pred_col = f"Pred_{chosen_model}"
                if pred_col in eval_df.columns:
                    d1, d2 = st.columns(2)
                    with d1:
                        fig_avp = px.scatter(
                            eval_df,
                            x="Actual",
                            y=pred_col,
                            labels={"Actual": "Actual ETA (min)", pred_col: "Predicted ETA (min)"},
                            title=f"Actual vs. Predicted ETA ({chosen_model})",
                        )
                        min_v = float(min(eval_df["Actual"].min(), eval_df[pred_col].min()))
                        max_v = float(max(eval_df["Actual"].max(), eval_df[pred_col].max()))
                        fig_avp.add_trace(
                            go.Scatter(x=[min_v, max_v], y=[min_v, max_v], mode="lines", name="Ideal fit", line=dict(dash="dash"))
                        )
                        st.plotly_chart(fig_avp, width="stretch")
                    with d2:
                        residuals = eval_df["Actual"] - eval_df[pred_col]
                        fig_res = px.histogram(
                            x=residuals,
                            nbins=25,
                            labels={"x": "Residual error (Actual - Predicted min)"},
                            title=f"Prediction error distribution ({chosen_model})",
                        )
                        st.plotly_chart(fig_res, width="stretch")

                st.divider()
                st.markdown("**Try a sample delivery prediction (What-If Optimizer)**")
                schema = st.session_state["eta_schema"]
                user_input: dict[str, object] = {}
                input_cols = st.columns(3)
                for idx, col in enumerate(schema["columns"]):
                    with input_cols[idx % 3]:
                        if col in schema["cat_cols"]:
                            opts = schema["cat_options"].get(col, ["Unknown"])
                            default = schema["modes"].get(col, opts[0])
                            def_idx = opts.index(default) if default in opts else 0
                            user_input[col] = st.selectbox(col, opts, index=def_idx, key=f"pred_{col}")
                        else:
                            default_val = float(schema["medians"].get(col, 0.0))
                            if pd.isna(default_val):
                                default_val = 0.0
                            user_input[col] = st.number_input(col, value=default_val, key=f"pred_{col}")

                if st.button("Predict delivery time & cost"):
                    one = pd.DataFrame([user_input], columns=schema["columns"])
                    estimate_eta = float(st.session_state["eta_models"][chosen_model].predict(one)[0])
                    p_cols = st.columns(2)
                    p_cols[0].success(f"Estimated delivery time ({chosen_model}): **{estimate_eta:.1f} minutes**")

                    if "cost_model" in st.session_state:
                        estimate_cost = float(st.session_state["cost_model"].predict(one)[0])
                        c_mae, _, c_r2 = st.session_state["cost_metrics"]
                        p_cols[1].info(
                            f"Estimated delivery cost (RF): **₹{estimate_cost:.2f}** (test MAE ₹{c_mae:.2f}, R² {c_r2:.2f})"
                        )

                    if "order_type" in user_input and set(schema["cat_options"].get("order_type", [])) >= {"Express", "Regular"}:
                        alt_type = "Express" if user_input["order_type"] == "Regular" else "Regular"
                        alt_df = one.copy()
                        alt_df["order_type"] = alt_type
                        alt_eta = float(st.session_state["eta_models"][chosen_model].predict(alt_df)[0])
                        diff = alt_eta - estimate_eta
                        direction = "faster" if diff < 0 else "slower"
                        st.caption(f"💡 Optimization insight: switching `order_type` to **{alt_type}** changes predicted ETA by {abs(diff):.1f} min ({direction}).")

    st.caption("Model results are demonstration results for the selected dataset, not a guarantee of real-world delivery performance.")

st.divider()
st.caption("Academic prototype • Review 2 • Synthetic demo data is illustrative; use actual collected data for final research claims.")
