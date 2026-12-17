# Delivery Time & Cost Optimizer — Working Prototype

A Streamlit prototype based on the Review 2 presentation: EDA, data cleansing & imputation, feature transformation & scaling, feature selection & PCA, and ETA prediction.

## Run on Windows (VS Code)

1. Extract the ZIP folder.
2. Open the extracted `delivery_optimizer_prototype` folder in VS Code.
3. Open Terminal → New Terminal.
4. (Recommended) Create a virtual environment:
   ```bash
   py -m venv .venv
   .venv\Scripts\activate
   ```
5. Install packages:
   ```bash
   pip install -r requirements.txt
   ```
6. Start the app:
   ```bash
   streamlit run app.py
   ```
7. A browser tab opens automatically. If not, copy the Local URL shown in the terminal (usually `http://localhost:8501`).

## What to demonstrate

1. **Overview:** show the dataset and workflow.
2. **EDA:** select `delivery_duration_min`, show its histogram, distance scatter plot and correlation heatmap.
3. **Data Cleaning:** show missing-value report, duplicates and IQR outlier report; click Apply cleaning; download cleaned CSV.
4. **Transformation:** choose standardization or normalization; click Run transformation; show encoded/scaled columns.
5. **Feature Selection & PCA:** show Random Forest feature importance and PCA explained variance.
6. **ETA Prediction:** click Train and evaluate ETA model; explain MAE, RMSE and R²; enter sample order details and predict ETA.

## Dataset notes

- `sample_data.csv` is **synthetic demonstration data**, not real Swiggy/Zomato operational data.
- Use the sidebar uploader to load your own CSV.
- Useful column names: `distance_km`, `restaurant_prep_time_min`, `delivery_duration_min`, `order_time`, `order_type`, `rider_availability`, `traffic`, `weather`, `delivery_cost_inr`.
- Some common aliases such as `delivery_time_min`, `delivery_time`, `prep_time`, `distance`, and `cost` are recognized.
- Keep the actual delivery duration column populated for supervised ETA training.
- Outliers are reported for review, not automatically removed.
- For a fair scientific ML workflow, fit preprocessing on training data only. The ETA prediction pipeline does this with a scikit-learn Pipeline.

## Presentation wording

"This prototype demonstrates the complete data preparation workflow for delivery ETA analysis. It first explores delivery-time distributions and relationships, then reports missing values, duplicates and potential outliers. It applies imputation, categorical encoding and scaling, ranks features, explores PCA, and trains a Random Forest regression model to estimate delivery duration. The included sample data is synthetic and is used only to demonstrate app functionality; real project conclusions must be based on our collected dataset."

