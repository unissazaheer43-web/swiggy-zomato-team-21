import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from sklearn.model_selection import train_test_split
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler, MinMaxScaler
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.decomposition import PCA

st.set_page_config(page_title="Delivery Optimizer | Swiggy & Zomato", page_icon="🚴", layout="wide")

st.markdown("""
<style>
.main {background-color:#f7f8fc;}
.block-container {padding-top:1.4rem; padding-bottom:2rem;}
.hero {background:linear-gradient(110deg,#151c3a,#273b70);padding:28px 30px;border-radius:18px;color:white;margin-bottom:18px;}
.hero h1 {color:white;font-size:2.1rem;margin:0;}
.hero p {color:#dce5ff;margin:8px 0 0 0;}
.small-note {font-size:0.86rem;color:#68738a;}
div[data-testid="stMetric"] {background:white;border:1px solid #e8ebf3;padding:14px;border-radius:12px;}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="hero">
  <h1>🚴 Delivery Time & Cost Optimizer</h1>
  <p>Swiggy / Zomato • Core Data Science Development & Exploratory Data Analysis</p>
</div>
""", unsafe_allow_html=True)

REQUIRED_HINTS = ["distance_km", "restaurant_prep_time_min", "delivery_duration_min"]
ALIASES = {
    "distance": "distance_km", "delivery_time": "delivery_duration_min",
    "delivery_time_min": "delivery_duration_min", "prep_time": "restaurant_prep_time_min",
    "prep_time_min": "restaurant_prep_time_min", "order_hour": "order_time",
    "cost": "delivery_cost_inr", "delivery_cost": "delivery_cost_inr",
    "rider_count": "rider_availability"
}

def make_demo_data():
    # A deterministic fallback if the sample CSV is unavailable.
    rng = np.random.default_rng(42)
    n = 500
    hour = rng.integers(8, 24, n)
    dist = np.clip(rng.gamma(2.2, 2, n), .4, 18)
    prep = np.clip(rng.normal(18, 6, n), 4, 45)
    traffic = rng.choice(["Low","Medium","High"], n, p=[.25,.5,.25])
    weather = rng.choice(["Clear","Rainy","Cloudy"], n)
    typ = rng.choice(["Regular","Express"], n)
    riders = rng.integers(1,8,n)
    te = pd.Series(traffic).map({"Low":2,"Medium":7,"High":13}).to_numpy()
    we = pd.Series(weather).map({"Clear":0,"Cloudy":2,"Rainy":6}).to_numpy()
    peak = np.where(((hour>=12)&(hour<=14))|((hour>=19)&(hour<=22)),5,0)
    dur = np.clip(8+dist*4+prep*.72+te+we+peak-np.where(typ=="Express",3,0)-riders*.45+rng.normal(0,4,n),12,110)
    return pd.DataFrame({
        "order_id":[f"ORD{i+1:04d}" for i in range(n)],
        "order_time":[f"{h:02d}:{m:02d}" for h,m in zip(hour,rng.integers(0,60,n))],
        "order_type":typ,"restaurant_prep_time_min":prep.round(1),
        "distance_km":dist.round(2),"rider_availability":riders,
        "traffic":traffic,"weather":weather,"delivery_duration_min":dur.round(1),
        "delivery_cost_inr":(25+dist*8+te*.6+rng.normal(0,5,n)).clip(20).round(2)
    })

@st.cache_data
def load_sample():
    try:
        return pd.read_csv("sample_data.csv")
    except Exception:
        return make_demo_data()

def standardize_columns(data):
    data = data.copy()
    data.columns = [str(c).strip().lower().replace(" ", "_") for c in data.columns]
    data = data.rename(columns={k:v for k,v in ALIASES.items() if k in data.columns})
    return data

with st.sidebar:
    st.header("📂 Dataset")
    upload = st.file_uploader("Upload your project CSV", type=["csv"])
    if upload is not None:
        try:
            raw = standardize_columns(pd.read_csv(upload))
            dataset_label = "Uploaded dataset"
        except Exception as e:
            st.error(f"Could not read CSV: {e}")
            raw = load_sample()
            dataset_label = "Demo dataset"
    else:
        raw = load_sample()
        dataset_label = "Synthetic demo dataset"
    st.success(dataset_label)