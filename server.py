"""Starlette web server for the ZestDrop Online Food Delivery & Cleaned Operations Platform."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pandas as pd
import uvicorn
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from backend import (
    ORDER_STAGES,
    SAMPLE_CSV_PATH,
    compute_delivery_distance_km,
    create_initial_state,
    df_to_json_records,
    get_restaurant_catalog,
    get_saved_locations,
    predict_delivery,
    safe_float,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

STATE = create_initial_state()


def serialize_ml_public(artifacts: dict[str, Any]) -> dict[str, Any]:
    """Strip non-JSON-serializable scikit-learn Pipeline objects before returning to client."""
    return {
        "eta_available": artifacts.get("eta_available", False),
        "cost_available": artifacts.get("cost_available", False),
        "comparison": artifacts.get("comparison", []),
        "best_model": artifacts.get("best_model"),
        "feature_importance": artifacts.get("feature_importance", []),
        "eval_points": artifacts.get("eval_points", []),
        "cost_metrics": artifacts.get("cost_metrics"),
        "schema": artifacts.get("schema"),
        "model_names": list(artifacts.get("models", {}).keys()),
    }


def build_bootstrap_payload() -> dict[str, Any]:
    """Assemble full dashboard & storefront initial state."""
    return {
        "dataset_name": STATE.dataset_name,
        "cleaning_report": STATE.cleaning_report,
        "analytics": STATE.analytics,
        "ml": serialize_ml_public(STATE.ml_artifacts),
        "restaurants": get_restaurant_catalog(),
        "saved_locations": get_saved_locations(),
        "orders": STATE.orders,
        "order_stages": ORDER_STAGES,
        "preview_records": df_to_json_records(STATE.cleaned_df.head(12)),
    }


async def home(_request: Request) -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


async def admin_page(_request: Request) -> FileResponse:
    return FileResponse(STATIC_DIR / "admin.html")


async def api_bootstrap(_request: Request) -> JSONResponse:
    return JSONResponse(build_bootstrap_payload())


async def api_upload(request: Request) -> JSONResponse:
    form = await request.form()
    upload = form.get("file")
    if upload is None:
        return JSONResponse({"error": "No CSV file uploaded."}, status_code=400)

    raw_bytes = await upload.read()
    try:
        df = pd.read_csv(io.BytesIO(raw_bytes))
    except Exception as exc:
        return JSONResponse({"error": f"Could not parse CSV: {exc}"}, status_code=400)

    if df.empty:
        return JSONResponse({"error": "Uploaded CSV has no rows."}, status_code=400)

    remove_duplicates = str(form.get("remove_duplicates", "true")).lower() == "true"
    num_impute = str(form.get("num_impute", "median"))
    impute_cat = str(form.get("impute_cat", "true")).lower() == "true"
    outlier_action = str(form.get("outlier_action", "winsorize"))

    STATE.load_and_process(
        df,
        dataset_name=getattr(upload, "filename", "uploaded_dataset.csv") or "uploaded_dataset.csv",
        remove_duplicates=remove_duplicates,
        num_impute=num_impute,
        impute_cat=impute_cat,
        outlier_action=outlier_action,
    )
    return JSONResponse(build_bootstrap_payload())


async def api_clean(request: Request) -> JSONResponse:
    body = await request.json()
    STATE.reclean(
        remove_duplicates=bool(body.get("remove_duplicates", True)),
        num_impute=str(body.get("num_impute", "median")),
        impute_cat=bool(body.get("impute_cat", True)),
        outlier_action=str(body.get("outlier_action", "winsorize")),
    )
    return JSONResponse(build_bootstrap_payload())


async def api_reset_sample(_request: Request) -> JSONResponse:
    df = pd.read_csv(SAMPLE_CSV_PATH)
    STATE.load_and_process(df, dataset_name="sample_data.csv")
    return JSONResponse(build_bootstrap_payload())


async def api_download_sample(_request: Request) -> Response:
    content = SAMPLE_CSV_PATH.read_bytes()
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sample_data.csv"'},
    )


async def api_download_cleaned(_request: Request) -> Response:
    csv_bytes = STATE.cleaned_df.to_csv(index=False).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="cleaned_delivery_data.csv"'},
    )


async def api_records(request: Request) -> JSONResponse:
    q = request.query_params
    df = STATE.cleaned_df.copy()

    for filter_col in ("traffic", "weather", "order_type", "peak_period"):
        val = q.get(filter_col, "").strip()
        if val and val != "All" and filter_col in df.columns:
            df = df[df[filter_col].astype(str) == val]

    search = q.get("search", "").strip().lower()
    if search:
        mask = df.apply(lambda row: row.astype(str).str.lower().str.contains(search, regex=False).any(), axis=1)
        df = df[mask]

    page = max(1, int(q.get("page", 1)))
    page_size = min(50, max(5, int(q.get("page_size", 15))))
    total = len(df)
    start = (page - 1) * page_size
    page_df = df.iloc[start : start + page_size]

    return JSONResponse(
        {
            "total": total,
            "page": page,
            "page_size": page_size,
            "columns": list(df.columns),
            "records": df_to_json_records(page_df),
        }
    )


async def api_predict(request: Request) -> JSONResponse:
    body = await request.json()
    model_name = body.get("model_name")
    features = body.get("features", body)
    result = predict_delivery(STATE.ml_artifacts, features, model_name=model_name)
    return JSONResponse(result)


async def api_restaurant_quotes(request: Request) -> JSONResponse:
    body = await request.json()
    traffic = str(body.get("traffic", "Medium"))
    weather = str(body.get("weather", "Clear"))
    riders = int(safe_float(body.get("rider_availability"), 4))
    hour = int(safe_float(body.get("order_hour"), 20))
    order_type = str(body.get("order_type", "Regular"))
    customer_lat = body.get("customer_lat")
    customer_lng = body.get("customer_lng")

    quotes = {}
    for rst in get_restaurant_catalog():
        if customer_lat is not None and customer_lng is not None:
            dist = compute_delivery_distance_km(
                safe_float(customer_lat, 12.9719),
                safe_float(customer_lng, 77.6412),
                rst["lat"],
                rst["lng"],
            )
        else:
            dist = round(max(0.5, rst["base_distance_km"]), 2)

        pred = predict_delivery(
            STATE.ml_artifacts,
            {
                "distance_km": dist,
                "restaurant_prep_time_min": rst["base_prep_min"],
                "traffic": traffic,
                "weather": weather,
                "order_type": order_type,
                "rider_availability": riders,
                "order_hour": hour,
            },
        )
        quotes[rst["id"]] = {
            "distance_km": dist,
            "zone_tier": "Hyperlocal" if dist <= 4.0 else ("Standard" if dist <= 8.0 else "Extended"),
            "prep_min": rst["base_prep_min"],
            "eta_min": pred["eta_min"],
            "cost_inr": pred["cost_inr"],
            "express_eta_min": pred.get("express_eta_min", max(10.0, round(pred["eta_min"] - 3.5, 1))),
            "regular_eta_min": pred.get("regular_eta_min", pred["eta_min"]),
            "model_used": pred["model_used"],
        }
    return JSONResponse({"quotes": quotes})


async def api_place_order(request: Request) -> JSONResponse:
    body = await request.json()
    items = body.get("items", [])
    if not items:
        return JSONResponse({"error": "Cart is empty. Add at least one dish."}, status_code=400)
    order = STATE.create_order(body)
    return JSONResponse({"order": order, "orders": STATE.orders})


async def api_advance_order(request: Request) -> JSONResponse:
    order_id = request.path_params["order_id"]
    for order in STATE.orders:
        if order["order_id"] == order_id:
            if order["stage_index"] < len(ORDER_STAGES) - 1:
                order["stage_index"] += 1
                order["stage"] = ORDER_STAGES[order["stage_index"]]
            return JSONResponse({"order": order, "orders": STATE.orders})
    return JSONResponse({"error": "Order not found."}, status_code=404)


async def api_set_order_stage(request: Request) -> JSONResponse:
    order_id = request.path_params["order_id"]
    body = await request.json()
    stage_idx = max(0, min(len(ORDER_STAGES) - 1, int(safe_float(body.get("stage_index"), 0))))
    for order in STATE.orders:
        if order["order_id"] == order_id:
            order["stage_index"] = stage_idx
            order["stage"] = ORDER_STAGES[stage_idx]
            return JSONResponse({"order": order, "orders": STATE.orders})
    return JSONResponse({"error": "Order not found."}, status_code=404)


async def api_export_orders(_request: Request) -> Response:
    if not STATE.orders:
        csv_bytes = b"order_id,customer_name,restaurant_name,stage,total_inr\n"
    else:
        rows = [
            {
                "order_id": o["order_id"],
                "created_at": o["created_at"],
                "customer_name": o["customer_name"],
                "delivery_address": o["delivery_address"],
                "restaurant_name": o["restaurant_name"],
                "zone": o["zone"],
                "items_count": sum(int(i.get("qty", 1)) for i in o.get("items", [])),
                "order_type": o["order_type"],
                "distance_km": o["distance_km"],
                "restaurant_prep_time_min": o["restaurant_prep_time_min"],
                "traffic": o["traffic"],
                "weather": o["weather"],
                "rider_availability": o["rider_availability"],
                "predicted_eta_min": o["predicted_eta_min"],
                "delivery_cost_inr": o["delivery_cost_inr"],
                "total_inr": o["total_inr"],
                "stage": o["stage"],
                "rider_name": o["rider_name"],
            }
            for o in STATE.orders
        ]
        csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="zestdrop_orders.csv"'},
    )


routes = [
    Route("/", home),
    Route("/admin", admin_page),
    Route("/api/bootstrap", api_bootstrap),
    Route("/api/upload", api_upload, methods=["POST"]),
    Route("/api/clean", api_clean, methods=["POST"]),
    Route("/api/reset-sample", api_reset_sample, methods=["POST"]),
    Route("/api/download/sample", api_download_sample),
    Route("/api/download/cleaned", api_download_cleaned),
    Route("/api/records", api_records),
    Route("/api/predict", api_predict, methods=["POST"]),
    Route("/api/restaurants/quotes", api_restaurant_quotes, methods=["POST"]),
    Route("/api/orders", api_place_order, methods=["POST"]),
    Route("/api/orders/export", api_export_orders),
    Route("/api/orders/{order_id}/advance", api_advance_order, methods=["POST"]),
    Route("/api/orders/{order_id}/stage", api_set_order_stage, methods=["POST"]),
    Mount("/static", StaticFiles(directory=STATIC_DIR), name="static"),
]

class NoCacheStaticMiddleware(BaseHTTPMiddleware):
    """Ensure HTML and static JS/CSS assets are never served stale from browser cache."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        path = request.url.path
        if path in {"/", "/admin"} or path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response


app = Starlette(routes=routes)
app.add_middleware(NoCacheStaticMiddleware)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)

