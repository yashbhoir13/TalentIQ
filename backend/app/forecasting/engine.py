from __future__ import annotations

import warnings
from datetime import date, timedelta
from typing import Any, Optional

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sqlalchemy.orm import Session
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from backend.app.models import Employee, ExitRecord, Organization, WorkforceForecast

warnings.filterwarnings("ignore")


def _next_month_start(d: date, steps: int = 1) -> date:
    y = d.year + (d.month - 1 + steps) // 12
    m = (d.month - 1 + steps) % 12 + 1
    return date(y, m, 1)


def _mae(actual: np.ndarray, pred: np.ndarray) -> float:
    return float(np.mean(np.abs(actual - pred)))


def _rmse(actual: np.ndarray, pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((actual - pred) ** 2)))


def _forecast_series(
    values: list[float],
    *,
    horizon: int = 6,
    model_name: str,
) -> tuple[list[float], list[float], list[float], Optional[float], Optional[float]]:
    """Generate point forecasts, 90% uncertainty bounds, and holdout backtest MAE/RMSE."""
    arr = np.asarray(values, dtype=float)
    n = len(arr)
    test_len = min(3, max(1, n // 4))
    train = arr[:-test_len]
    test = arr[-test_len:]

    def _fit_predict(series: np.ndarray, steps: int) -> np.ndarray:
        if model_name == "moving_average":
            win = min(3, len(series))
            avg = float(np.mean(series[-win:]))
            return np.full(steps, avg)
        if model_name == "linear_regression":
            x = np.arange(len(series)).reshape(-1, 1)
            reg = LinearRegression().fit(x, series)
            future_x = np.arange(len(series), len(series) + steps).reshape(-1, 1)
            return reg.predict(future_x)
        if model_name == "exponential_smoothing":
            if len(series) >= 4:
                fit = ExponentialSmoothing(series, trend="add", seasonal=None).fit(optimized=True)
            else:
                fit = ExponentialSmoothing(series, trend=None, seasonal=None).fit(optimized=True)
            return np.asarray(fit.forecast(steps), dtype=float)
        if model_name == "arima":
            fit = ARIMA(series, order=(1, 1, 0)).fit()
            return np.asarray(fit.forecast(steps), dtype=float)
        raise ValueError(f"Unsupported forecasting model: {model_name}")

    # Backtest
    bt_pred = _fit_predict(train, test_len)
    mae_val = round(_mae(test, bt_pred), 2)
    rmse_val = round(_rmse(test, bt_pred), 2)

    # Refit on full series for forward forecast
    fwd = _fit_predict(arr, horizon)
    std_err = max(rmse_val, float(np.std(arr)) * 0.1, 1.0)
    z90 = 1.645
    lower = [round(max(0.0, float(v - z90 * std_err * np.sqrt(i + 1))), 2) for i, v in enumerate(fwd)]
    upper = [round(float(v + z90 * std_err * np.sqrt(i + 1)), 2) for i, v in enumerate(fwd)]
    preds = [round(max(0.0, float(v)), 2) for v in fwd]
    return preds, lower, upper, mae_val, rmse_val


def run_workforce_forecast(
    db: Session,
    *,
    organization_id: str,
    metric_name: str = "headcount",
    horizon_months: int = 6,
    department_id: Optional[str] = None,
) -> dict[str, Any]:
    """Compare Moving Average, Exponential Smoothing, ARIMA, and Linear Regression on actual DB history."""
    emp_q = db.query(Employee).filter(Employee.organization_id == organization_id)
    if department_id:
        emp_q = emp_q.filter(Employee.department_id == department_id)
    employees = emp_q.all()

    if metric_name == "workforce_cost":
        org = db.query(Organization).filter(Organization.id == organization_id).first()
        if not org or not org.payroll_authorized:
            return {
                "has_sufficient_history": False,
                "metric_name": metric_name,
                "message": "Workforce cost forecasting requires authorized payroll data.",
                "history": [],
                "forecasts": [],
                "model_comparison": [],
            }

    hire_dates = [e.hire_date for e in employees if e.hire_date]
    if not employees or not hire_dates:
        return {
            "has_sufficient_history": False,
            "metric_name": metric_name,
            "message": (
                "Insufficient authorized historical employee records to produce statistical forecasts. "
                "Connect Zoho People or ingest historical workforce events first."
            ),
            "history": [],
            "forecasts": [],
            "model_comparison": [],
        }

    exits_q = db.query(ExitRecord).filter(ExitRecord.organization_id == organization_id)
    if department_id:
        exits_q = exits_q.filter(ExitRecord.department_id == department_id)
    exits = exits_q.all()

    today = date.today()
    cutoff = date(today.year, today.month, 1) - timedelta(days=1)  # last completed month
    earliest = min(hire_dates)
    start_month = date(earliest.year, earliest.month, 1)
    # Limit lookback to 36 months for stability
    min_allowed = _next_month_start(date(cutoff.year, cutoff.month, 1), -35)
    if start_month < min_allowed:
        start_month = min_allowed

    periods: list[date] = []
    values: list[float] = []
    cursor = start_month
    end_month = date(cutoff.year, cutoff.month, 1)
    while cursor <= end_month:
        next_m = _next_month_start(cursor, 1)
        m_end = next_m - timedelta(days=1)
        if metric_name == "headcount":
            val = float(
                sum(
                    1
                    for e in employees
                    if (e.hire_date is None or e.hire_date <= m_end)
                    and (e.exit_date is None or e.exit_date > m_end)
                )
            )
        elif metric_name == "attrition_count":
            val = float(sum(1 for x in exits if cursor <= x.exit_date <= m_end))
        elif metric_name == "hiring_demand":
            val = float(sum(1 for e in employees if e.hire_date and cursor <= e.hire_date <= m_end))
        elif metric_name == "workforce_cost":
            monthly_costs = [
                float(e.annual_cost_amount) / 12.0
                for e in employees
                if e.annual_cost_amount is not None
                and (e.hire_date is None or e.hire_date <= m_end)
                and (e.exit_date is None or e.exit_date > m_end)
            ]
            val = float(sum(monthly_costs))
        else:
            raise ValueError(f"Unsupported forecast metric: {metric_name}")
        periods.append(cursor)
        values.append(val)
        cursor = next_m

    if len(values) < 6:
        return {
            "has_sufficient_history": False,
            "metric_name": metric_name,
            "months_available": len(values),
            "data_cutoff_date": cutoff.isoformat(),
            "message": (
                f"Only {len(values)} monthly period(s) available. At least 6 months of actual history "
                "are required for backtested time-series forecasting."
            ),
            "history": [
                {"period": p.strftime("%Y-%m"), "value": v, "is_forecast": False}
                for p, v in zip(periods, values)
            ],
            "forecasts": [],
            "model_comparison": [],
        }

    models = ["moving_average", "exponential_smoothing", "linear_regression", "arima"]
    comparison: list[dict[str, Any]] = []
    model_results: dict[str, tuple[list[float], list[float], list[float], Optional[float], Optional[float]]] = {}

    for m in models:
        try:
            res = _forecast_series(values, horizon=horizon_months, model_name=m)
            model_results[m] = res
            comparison.append({"model_name": m, "mae": res[3], "rmse": res[4], "status": "ok"})
        except Exception as exc:
            comparison.append({"model_name": m, "mae": None, "rmse": None, "status": f"skipped: {exc}"})

    valid = [c for c in comparison if c["rmse"] is not None]
    if not valid:
        raise RuntimeError("All forecasting models failed on the available series.")
    best = min(valid, key=lambda c: c["rmse"])
    best_model = best["model_name"]
    preds, lower, upper, best_mae, best_rmse = model_results[best_model]

    assumptions = (
        f"Selected '{best_model}' by lowest holdout RMSE ({best_rmse}). "
        "Assumes historical trend and variance structure continue without major restructures, M&A, or hiring freezes. "
        "Forecast intervals represent approximate 90% uncertainty ranges — NEVER actual employee counts."
    )

    # Refresh persisted forecasts for this org/metric
    db.query(WorkforceForecast).filter(
        WorkforceForecast.organization_id == organization_id,
        WorkforceForecast.metric_name == metric_name,
        WorkforceForecast.department_id == department_id,
    ).delete(synchronize_session=False)

    forecast_points: list[dict[str, Any]] = []
    for idx in range(horizon_months):
        f_period = _next_month_start(end_month, idx + 1)
        db.add(
            WorkforceForecast(
                organization_id=organization_id,
                metric_name=metric_name,
                department_id=department_id,
                model_name=best_model,
                data_cutoff_date=cutoff,
                forecast_period=f_period,
                predicted_value=preds[idx],
                lower_bound=lower[idx],
                upper_bound=upper[idx],
                mae=best_mae,
                rmse=best_rmse,
                assumptions=assumptions,
            )
        )
        forecast_points.append(
            {
                "period": f_period.strftime("%Y-%m"),
                "predicted_value": preds[idx],
                "lower_bound": lower[idx],
                "upper_bound": upper[idx],
                "is_forecast": True,
            }
        )
    db.commit()

    return {
        "has_sufficient_history": True,
        "metric_name": metric_name,
        "selected_model": best_model,
        "data_cutoff_date": cutoff.isoformat(),
        "assumptions": assumptions,
        "model_comparison": sorted(comparison, key=lambda c: (c["rmse"] is None, c["rmse"] or 9e9)),
        "history": [
            {"period": p.strftime("%Y-%m"), "actual_value": v, "is_forecast": False}
            for p, v in zip(periods, values)
        ],
        "forecasts": forecast_points,
    }
