"""Daily ranking objectives and a chronological classifier search and calibration."""

import numpy as np
import optuna
from scipy.special import expit, logit
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from .data import FEATURES, matrix
from .metrics import rank
from .models import build, suggest

KEYS = ["cutoff", "order_id", "deadline"]
CAPACITY = 100
TRIALS = 8
THREADS = 4


def _partition(ordered):
    cutoffs = ordered.cutoff.drop_duplicates()
    if len(cutoffs) < 3:
        raise ValueError("Challenger search needs at least three training mornings")
    width = max(1, len(cutoffs) // 5)
    search_start, calibration_start = cutoffs.iloc[[-2 * width, -width]]
    calibration = ordered.loc[ordered.cutoff.ge(calibration_start)]
    before_calibration = ordered.loc[
        ordered.cutoff.lt(calibration_start)
        & ordered.received_at.lt(calibration_start.normalize())
        & ~ordered.order_id.isin(calibration.order_id)
    ]
    search = before_calibration.loc[before_calibration.cutoff.ge(search_start)]
    search_fit = before_calibration.loc[
        before_calibration.cutoff.lt(search_start)
        & before_calibration.received_at.lt(search_start.normalize())
        & ~before_calibration.order_id.isin(search.order_id)
    ]
    for name, block in (("search fit", search_fit), ("search validation", search),
                        ("calibration", calibration)):
        if block.target.nunique() != 2:
            raise ValueError(f"Challenger {name} needs both target classes")
    return search_fit, search, before_calibration, calibration, search_start, calibration_start


def _describe(block):
    return dict(rows=len(block), orders=int(block.order_id.nunique()),
                first_cutoff=block.cutoff.min().isoformat(), last_cutoff=block.cutoff.max().isoformat())


def _fit_classifier(block, params, weighted, seed):
    weights = None
    if weighted:
        weights = 1 / block.groupby("order_id").order_id.transform("size")
        weights = weights / weights.mean()
    model = build("xgboost", params, seed, THREADS)
    return model.fit(block[FEATURES], block.target, model__sample_weight=weights)


def _tune(search_fit, search, base_params, weighted, seed):
    study = optuna.create_study(direction="maximize",
                                sampler=optuna.samplers.TPESampler(seed=seed, n_startup_trials=3))
    trials = []

    def objective(trial):
        params = {**base_params, **suggest(trial, "xgboost"),
                  "reg_lambda": trial.suggest_float("reg_lambda", 0.1, 20.0, log=True)}
        model = _fit_classifier(search_fit, params, weighted, seed)
        scores = model.predict_proba(search[FEATURES])[:, 1]
        ranked = rank(search, scores)
        first = ranked.loc[ranked["rank"].le(CAPACITY) & search.target.eq(1)].drop_duplicates("order_id")
        warning = (first.deadline - first.cutoff).dt.total_seconds() / 3600
        median = float(warning.median()) if len(first) else 0.0
        trials.append(dict(trial=trial.number, params=params, unique_late=len(first), median_hours=median))
        return len(first) + median / (1 + median)

    study.optimize(objective, n_trials=TRIALS)
    best = max(trials, key=lambda result: (result["unique_late"], result["median_hours"]))
    return best, dict(trial_count=len(trials), trials=trials, search_fit=_describe(search_fit),
                      search_validation=_describe(search))


def _log_odds(probability):
    return logit(np.clip(probability.astype(float), 1e-7, 1 - 1e-7))


def _calibrate(model, block):
    probability = model.predict_proba(block[FEATURES])[:, 1]
    logistic = LogisticRegression().fit(_log_odds(probability).reshape(-1, 1), block.target)
    slope = float(logistic.coef_[0, 0])
    intercept = float(logistic.intercept_[0])
    if slope <= 0:
        # A non-increasing fit reduces to a constant under monotone calibration.
        slope = 0.0
        intercept = float(logit(block.target.mean()))
    return dict(
        method="sigmoid_log_odds", slope=slope, intercept=intercept, **_describe(block)
    )


def fit_models(train, y, base_settings, seed=1729):
    """Fit a challenger bundle and return it with JSON-safe fit metadata.

    Rankers use all fold training rows grouped by morning. The classifier
    selects settings and calibrates on later, order-disjoint training blocks.
    The caller supplies the received_at timestamp for each known training label.
    """
    from lightgbm import LGBMRanker
    from xgboost import XGBRanker

    settings = dict(base_settings)
    if settings.pop("family") != "xgboost":
        raise ValueError("Expected frozen XGBoost settings")
    weighted = settings.pop("weighted")
    if (train.empty or not train.index.is_unique or not y.index.equals(train.index)
            or not y.isin([0, 1]).all() or train.duplicated(KEYS[:2]).any()):
        raise ValueError("Expected unique training snapshots and aligned binary targets")
    if "received_at" not in train or not train.received_at.gt(train.cutoff).all():
        raise ValueError("Expected receipt times after their training snapshots")

    ordered = train[[*KEYS, "received_at"]].join(matrix(train[FEATURES]))
    ordered = ordered.assign(target=y.astype(int)).sort_values(KEYS)
    search_fit, search, classifier_fit, calibration, search_start, calibration_start = _partition(ordered)
    daily = ordered.groupby("cutoff", sort=False).size().to_numpy()

    xgb_params = {**settings, "objective": "rank:ndcg", "eval_metric": "ndcg@100", "tree_method": "hist",
                  "lambdarank_pair_method": "topk", "lambdarank_num_pair_per_sample": CAPACITY}
    lambda_params = dict(objective="lambdarank", n_estimators=settings["n_estimators"],
                         learning_rate=settings["learning_rate"], max_depth=settings["max_depth"],
                         num_leaves=min(31, 2 ** settings["max_depth"]), min_child_samples=30,
                         lambdarank_truncation_level=CAPACITY + 10, verbosity=-1,
                         deterministic=True, force_col_wise=True)
    with threadpool_limits(limits=THREADS):
        xgb = XGBRanker(**xgb_params, random_state=seed, n_jobs=THREADS)
        xgb.fit(ordered[FEATURES], ordered.target, group=daily)
        lgb = LGBMRanker(**lambda_params, random_state=seed, n_jobs=THREADS)
        lgb.fit(ordered[FEATURES], ordered.target, group=daily)
        best, search_metadata = _tune(search_fit, search, settings, weighted, seed)
        model = _fit_classifier(classifier_fit, best["params"], weighted, seed)
        calibration_metadata = _calibrate(model, calibration)

    metadata = dict(seed=seed, threads=THREADS, ranking_group="cutoff", ranking_groups=len(daily),
                    xgb_rank=xgb_params, lambda_rank=lambda_params,
                    tuned=dict(selected_trial=best["trial"], params=best["params"], weighted=weighted,
                               search_label_stop=search_start.normalize().isoformat(),
                               classifier_label_stop=calibration_start.normalize().isoformat(),
                               classifier_fit=_describe(classifier_fit), **search_metadata),
                    calibration=calibration_metadata)
    bundle = dict(xgb_rank=xgb, lambda_rank=lgb, tuned=model,
                  calibration={key: calibration_metadata[key] for key in ["slope", "intercept"]})
    return bundle, metadata


def predict_scores(bundle, val):
    """Score predictors in their original row order using a fitted bundle."""
    validation = matrix(val[FEATURES])
    with threadpool_limits(limits=THREADS):
        tuned = bundle["tuned"].predict_proba(validation)[:, 1]
        calibration = bundle["calibration"]
        calibrated = expit(calibration["intercept"] + calibration["slope"] * _log_odds(tuned))
        return dict(xgb_rank=bundle["xgb_rank"].predict(validation),
                    lambda_rank=bundle["lambda_rank"].predict(validation),
                    tuned=tuned, tuned_calibrated=calibrated)


def fit_scores(train, y, val, base_settings, seed=1729):
    """Return scores and fit details for an order-disjoint outer fold."""
    if (val.empty or train.cutoff.max() >= val.cutoff.min()
            or train.order_id.isin(val.order_id).any()):
        raise ValueError("Expected chronological, order-disjoint folds")
    bundle, metadata = fit_models(train, y, base_settings, seed)
    return predict_scores(bundle, val), metadata
