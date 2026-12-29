from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.database.base import utcnow
from backend.app.models import AttritionPrediction, ModelEvaluation, ModelVersion

# Explicitly excluded sensitive/protected characteristics and identifier/constant columns
EXCLUDED_PROTECTED_OR_ID_COLUMNS = [
    "Age",
    "Gender",
    "MaritalStatus",
    "EmployeeNumber",
    "EmployeeCount",
    "Over18",
    "StandardHours",
]

# Allowed work-context & operational features (no protected personal attributes)
NUMERIC_FEATURES = [
    "DistanceFromHome",
    "JobLevel",
    "MonthlyIncome",
    "NumCompaniesWorked",
    "PercentSalaryHike",
    "TotalWorkingYears",
    "TrainingTimesLastYear",
    "YearsAtCompany",
    "YearsInCurrentRole",
    "YearsSinceLastPromotion",
    "YearsWithCurrManager",
]

CATEGORICAL_FEATURES = [
    "BusinessTravel",
    "Department",
    "JobRole",
    "OverTime",
]

PUBLIC_DATASET_URL = (
    "https://raw.githubusercontent.com/mrc03/IBM-HR-Analytics-Employee-Attrition-Performance/"
    "master/WA_Fn-UseC_-HR-Employee-Attrition.csv"
)


def _load_public_attrition_df(dataset_path: Optional[str] = None) -> pd.DataFrame:
    settings = get_settings()
    path = Path(dataset_path or settings.public_attrition_dataset_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Historical public attrition dataset not found at '{path}'. "
            f"Download the documented IBM HR Analytics Employee Attrition CSV from {PUBLIC_DATASET_URL} "
            "or pass an authorized local CSV path."
        )
    df = pd.read_csv(path)
    if "Attrition" not in df.columns:
        raise ValueError("Dataset must contain 'Attrition' target column ('Yes'/'No').")
    return df


def _build_candidate_models(random_state: int = 42) -> tuple[dict[str, Any], list[str]]:
    models: dict[str, Any] = {
        "logistic_regression": LogisticRegression(
            max_iter=1000, class_weight="balanced", random_state=random_state
        ),
        "decision_tree": DecisionTreeClassifier(
            max_depth=6, min_samples_leaf=10, class_weight="balanced", random_state=random_state
        ),
        "random_forest": RandomForestClassifier(
            n_estimators=200,
            max_depth=10,
            min_samples_leaf=5,
            class_weight="balanced",
            random_state=random_state,
            n_jobs=-1,
        ),
        "gradient_boosting": GradientBoostingClassifier(
            n_estimators=150,
            learning_rate=0.05,
            max_depth=3,
            random_state=random_state,
        ),
    }
    notes: list[str] = []
    try:
        from xgboost import XGBClassifier  # type: ignore

        models["xgboost"] = XGBClassifier(
            n_estimators=150,
            learning_rate=0.05,
            max_depth=4,
            eval_metric="logloss",
            random_state=random_state,
        )
    except ImportError:
        notes.append("XGBoost not installed in this environment; skipped gracefully.")
    return models, notes


def _extract_top_features(pipeline: Pipeline, top_k: int = 12) -> list[dict[str, Any]]:
    try:
        preprocessor: ColumnTransformer = pipeline.named_steps["preprocessor"]
        clf = pipeline.named_steps["model"]
        names = list(preprocessor.get_feature_names_out())
        if hasattr(clf, "feature_importances_"):
            scores = clf.feature_importances_
        elif hasattr(clf, "coef_"):
            scores = np.abs(clf.coef_[0])
        else:
            return []
        pairs = sorted(zip(names, scores), key=lambda x: -float(x[1]))[:top_k]
        return [
            {
                "feature": name.replace("num__", "").replace("cat__", ""),
                "importance": round(float(score), 4),
            }
            for name, score in pairs
        ]
    except Exception:
        return []


def train_and_evaluate_public_attrition(
    db: Session,
    *,
    dataset_path: Optional[str] = None,
    version_tag: Optional[str] = None,
    include_compensation: bool = True,
) -> dict[str, Any]:
    """Train leakage-safe attrition models strictly on the public historical IBM HR dataset.
    Results are clearly tagged as data_scope='public_historical' and never mixed with org data.
    """
    settings = get_settings()
    df = _load_public_attrition_df(dataset_path)

    # Validate target and remove any sensitive/protected columns immediately
    y = (df["Attrition"].astype(str).str.strip().str.lower() == "yes").astype(int)
    selected_num = [
        c for c in NUMERIC_FEATURES
        if c in df.columns and (include_compensation or c not in {"MonthlyIncome", "PercentSalaryHike"})
    ]
    selected_cat = [c for c in CATEGORICAL_FEATURES if c in df.columns]
    used_features = selected_num + selected_cat
    if not used_features:
        raise ValueError("No eligible non-protected feature columns found in dataset.")

    X = df[used_features].copy()

    # Stratified split BEFORE any preprocessing to prevent data leakage
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, stratify=y, random_state=42
    )

    preprocessor = ColumnTransformer(
        transformers=[
            (
                "num",
                Pipeline([("imputer", SimpleImputer(strategy="median")), ("scaler", StandardScaler())]),
                selected_num,
            ),
            (
                "cat",
                Pipeline(
                    [
                        ("imputer", SimpleImputer(strategy="most_frequent")),
                        ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
                    ]
                ),
                selected_cat,
            ),
        ],
        remainder="drop",
    )

    candidates, env_notes = _build_candidate_models(random_state=42)
    tag = version_tag or f"public-ibm-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

    class_dist = {
        "total_rows": int(len(df)),
        "train_rows": int(len(X_train)),
        "test_rows": int(len(X_test)),
        "attrition_yes_count": int(y.sum()),
        "attrition_no_count": int((1 - y).sum()),
        "positive_rate_pct": round(float(y.mean() * 100.0), 2),
    }

    limitations = (
        "Trained strictly on historical public benchmark data (IBM HR Analytics Employee Attrition CSV). "
        "Not derived from any live company records. Class imbalance is present (~16% positive). "
        "Protected personal attributes (Age, Gender, MaritalStatus) are excluded. "
        "Risk scores are probabilistic organizational indicators — never confirmed future resignations "
        "and must NOT be used to rank, penalize, hire, or terminate individual employees. "
        + " ".join(env_notes)
    ).strip()

    best_alg = ""
    best_pr_auc = -1.0
    best_pipeline: Optional[Pipeline] = None
    eval_outputs: list[dict[str, Any]] = []

    for alg_name, estimator in candidates.items():
        pipe = Pipeline([("preprocessor", preprocessor), ("model", estimator)])
        pipe.fit(X_train, y_train)
        probs = pipe.predict_proba(X_test)[:, 1]
        preds = (probs >= 0.5).astype(int)

        prec = float(precision_score(y_test, preds, zero_division=0))
        rec = float(recall_score(y_test, preds, zero_division=0))
        f1 = float(f1_score(y_test, preds, zero_division=0))
        roc = float(roc_auc_score(y_test, probs))
        pr_auc = float(average_precision_score(y_test, probs))
        brier = float(brier_score_loss(y_test, probs))
        tn, fp, fn, tp = confusion_matrix(y_test, preds).ravel()

        prob_true, prob_pred = calibration_curve(y_test, probs, n_bins=8, strategy="quantile")
        calib = [
            {"mean_predicted": round(float(p), 4), "fraction_positive": round(float(t), 4)}
            for t, p in zip(prob_true, prob_pred)
        ]
        top_feats = _extract_top_features(pipe)

        eval_outputs.append(
            {
                "algorithm": alg_name,
                "precision": round(prec, 4),
                "recall": round(rec, 4),
                "f1_score": round(f1, 4),
                "roc_auc": round(roc, 4),
                "pr_auc": round(pr_auc, 4),
                "brier_score": round(brier, 4),
                "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
                "calibration_curve": calib,
                "feature_importances": top_feats,
                "pipeline": pipe,
            }
        )
        if pr_auc > best_pr_auc:
            best_pr_auc = pr_auc
            best_alg = alg_name
            best_pipeline = pipe

    # Persist winning model artifact
    os.makedirs(settings.ml_artifacts_dir, exist_ok=True)
    artifact_path = str(Path(settings.ml_artifacts_dir) / f"{tag}_{best_alg}.joblib")
    if best_pipeline is not None:
        joblib.dump(best_pipeline, artifact_path)

    # Mark prior public models inactive
    db.query(ModelVersion).filter(ModelVersion.data_scope == "public_historical").update(
        {ModelVersion.is_active: False}
    )

    mv = ModelVersion(
        organization_id=None,
        model_name="talentiq_attrition_benchmark",
        algorithm=best_alg,
        version_tag=tag,
        data_scope="public_historical",
        dataset_label="IBM HR Analytics Employee Attrition (Historical Public Benchmark)",
        training_rows=int(len(df)),
        feature_list_json=used_features,
        excluded_protected_features_json=EXCLUDED_PROTECTED_OR_ID_COLUMNS,
        artifact_path=artifact_path,
        validation_strategy="80/20 Stratified Split (preprocessing fit inside training fold only)",
        limitations_notes=limitations,
        is_active=True,
        trained_at=utcnow(),
    )
    db.add(mv)
    db.flush()

    for ev in eval_outputs:
        db.add(
            ModelEvaluation(
                model_version_id=mv.id,
                algorithm=ev["algorithm"],
                precision=ev["precision"],
                recall=ev["recall"],
                f1_score=ev["f1_score"],
                roc_auc=ev["roc_auc"],
                pr_auc=ev["pr_auc"],
                brier_score=ev["brier_score"],
                confusion_matrix_json=ev["confusion_matrix"],
                calibration_curve_json=ev["calibration_curve"],
                feature_importances_json=ev["feature_importances"],
                class_distribution_json=class_dist,
                evaluated_at=utcnow(),
            )
        )

    # Compute aggregate group-level risk summaries on the held-out test split (never individual rankings)
    if best_pipeline is not None:
        test_probs = best_pipeline.predict_proba(X_test)[:, 1]
        best_feats = next(
            (e["feature_importances"][:5] for e in eval_outputs if e["algorithm"] == best_alg),
            [],
        )
        scored = X_test.copy()
        scored["_risk"] = test_probs
        if "YearsAtCompany" in scored.columns:
            scored["_tenure_band"] = pd.cut(
                scored["YearsAtCompany"],
                bins=[-0.1, 1, 3, 6, 50],
                labels=["< 1 yr", "1-3 yrs", "3-6 yrs", "6+ yrs"],
            ).astype(str)

        group_cols = [
            ("department", "Department"),
            ("job_role", "JobRole"),
            ("tenure_band", "_tenure_band"),
        ]
        for level_name, col in group_cols:
            if col not in scored.columns:
                continue
            for key, grp in scored.groupby(col):
                avg_risk = float(grp["_risk"].mean())
                risk_band = "elevated" if avg_risk >= 0.45 else ("moderate" if avg_risk >= 0.25 else "low")
                coverage = round(float((1.0 - grp[used_features].isna().mean().mean()) * 100.0), 1)
                db.add(
                    AttritionPrediction(
                        organization_id=None,
                        model_version_id=mv.id,
                        data_scope="public_historical",
                        aggregation_level=level_name,
                        group_key=str(key),
                        sample_size=int(len(grp)),
                        estimated_risk_score=round(avg_risk, 4),
                        risk_band=risk_band,
                        data_coverage_pct=coverage,
                        top_factors_json=best_feats,
                        predicted_at=utcnow(),
                    )
                )

    db.commit()
    return {
        "model_version_id": mv.id,
        "version_tag": tag,
        "best_algorithm": best_alg,
        "data_scope": "public_historical",
        "class_distribution": class_dist,
        "evaluations": [
            {k: v for k, v in ev.items() if k != "pipeline"} for ev in eval_outputs
        ],
        "limitations": limitations,
    }


def get_public_attrition_report(db: Session) -> dict[str, Any]:
    mv = (
        db.query(ModelVersion)
        .filter(
            ModelVersion.data_scope == "public_historical",
            ModelVersion.is_active.is_(True),
        )
        .order_by(ModelVersion.trained_at.desc())
        .first()
    )
    if not mv:
        return {
            "has_model": False,
            "data_scope": "public_historical",
            "message": (
                "No attrition benchmark model has been trained yet. Ensure the documented "
                "public IBM HR Analytics Employee Attrition CSV is present and trigger training."
            ),
            "dataset_url": PUBLIC_DATASET_URL,
            "excluded_protected_features": EXCLUDED_PROTECTED_OR_ID_COLUMNS,
        }

    evals = (
        db.query(ModelEvaluation)
        .filter(ModelEvaluation.model_version_id == mv.id)
        .order_by(ModelEvaluation.pr_auc.desc())
        .all()
    )
    preds = (
        db.query(AttritionPrediction)
        .filter(AttritionPrediction.model_version_id == mv.id)
        .order_by(AttritionPrediction.estimated_risk_score.desc())
        .all()
    )

    by_level: dict[str, list[dict[str, Any]]] = {}
    for p in preds:
        by_level.setdefault(p.aggregation_level, []).append(
            {
                "group_key": p.group_key,
                "sample_size": p.sample_size,
                "estimated_risk_score": p.estimated_risk_score,
                "risk_band": p.risk_band,
                "data_coverage_pct": p.data_coverage_pct,
                "top_factors": p.top_factors_json,
                "predicted_at": p.predicted_at.isoformat(),
            }
        )

    return {
        "has_model": True,
        "data_scope": "public_historical",
        "model_version": {
            "id": mv.id,
            "version_tag": mv.version_tag,
            "algorithm": mv.algorithm,
            "dataset_label": mv.dataset_label,
            "training_rows": mv.training_rows,
            "validation_strategy": mv.validation_strategy,
            "features_used": mv.feature_list_json,
            "excluded_protected_features": mv.excluded_protected_features_json,
            "limitations": mv.limitations_notes,
            "trained_at": mv.trained_at.isoformat(),
        },
        "evaluations": [
            {
                "algorithm": e.algorithm,
                "precision": e.precision,
                "recall": e.recall,
                "f1_score": e.f1_score,
                "roc_auc": e.roc_auc,
                "pr_auc": e.pr_auc,
                "brier_score": e.brier_score,
                "confusion_matrix": e.confusion_matrix_json,
                "calibration_curve": e.calibration_curve_json,
                "feature_importances": e.feature_importances_json,
                "class_distribution": e.class_distribution_json,
            }
            for e in evals
        ],
        "aggregate_risk_indicators": by_level,
    }
