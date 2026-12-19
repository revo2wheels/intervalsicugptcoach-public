# tier3_performance_intelligence.py
"""
Tier 3 — Performance Intelligence

Contracts:
    WDRM → Anaerobic Repeatability (W′ depletion behavior)
    ISDM → Durability (decoupling & session drift)
    NDLI → Neural Density (high-intensity clustering)

Weekly → 7d FULL dataset (high resolution)
Season → 90d LIGHT chronic aggregation + 7d acute overlay
"""


from audit_core.utils import debug
import pandas as pd
import numpy as np
from coaching_profile import COACH_PROFILE
from coaching_cheat_sheet import CHEAT_SHEET
from tier3_trail_execution import run_trail_execution

PI_VERSION = "PI_v1.62"
# ===========================================================
# Public Entry
# ===========================================================

def compute_performance_intelligence(context, contract_type="weekly"):
    """
    Tier-3 Performance Intelligence

    Weekly:
        High-resolution model using 7-day FULL.

    Season:
        Chronic aggregation using 90-day LIGHT
        + Acute overlay using 7-day FULL.
    """

    df_full = context.get("_df_scope_full")
    df_light = context.get("_df_light_90d")

    debug(context, f"[T3] Performance Intelligence start ({contract_type})")

    if contract_type in ("season", "summary"):
        result = _compute_season(context, df_light, df_full)

    else:
        acute = _compute_weekly(context, df_full)

        acute_has_signal = any([
            acute.get("durability", {}).get("state") is not None,
            acute.get("anaerobic_repeatability", {}).get("mean_depletion_pct_7d") is not None,
            (acute.get("neural_density", {}).get("rolling_joules_above_ftp_7d") or 0) > 0,
            acute.get("neural_density", {}).get("mean_efficiency_factor_7d") is not None,
            acute.get("neural_density", {}).get("mean_variability_index_7d") is not None,
        ])

        chronic_context = {}

        if not acute_has_signal and df_light is not None and not df_light.empty:
            season_like = _compute_season(context, df_light, df_full)
            chronic_context = season_like.get("chronic_state") or {}

        result = {
            **acute,
            "chronic_context": chronic_context,
            "acute_context_window": "7d_full",
            "chronic_context_window": "90d_light" if chronic_context else None,
        }

    # ✅ Make result visible to interpreter
    context["performance_intelligence"] = result
    context["PI_VERSION"] = PI_VERSION

    #Enviornmental factors
    compute_external_load_context(
        context,
        df_full
    )

    # --- Terrain Execution (conditional) ---
    run_trail_execution(context)

    # ✅ Now interpret using actual data
    interpretation = interpret_training_state(context)
    context["training_state"] = interpretation
    debug(context, f"[T3 OUTPUT KEYS] {list(result.keys())}")

    compute_nutrition_demand(context)
    compute_nutrition_balance(context)
    return context.get("performance_intelligence", result)


# ===========================================================
# WEEKLY (7-DAY FULL – DO NOT COMPROMISE)
# ===========================================================

def _compute_weekly(context, df_full):

    if df_full is None or df_full.empty:
        debug(context, "[T3] Weekly: No FULL data")
        return _empty_weekly()

    debug(context, f"[T3] Weekly FULL rows: {len(df_full)}")

    w_prime = pd.to_numeric(df_full.get("icu_w_prime"), errors="coerce")
    depletion = pd.to_numeric(df_full.get("icu_max_wbal_depletion"), errors="coerce")
    joules = pd.to_numeric(df_full.get("icu_joules_above_ftp"), errors="coerce")
    decoupling_raw = pd.to_numeric(df_full.get("decoupling"), errors="coerce")
    efficiency = pd.to_numeric(df_full.get("icu_efficiency_factor"), errors="coerce")
    variability = pd.to_numeric(df_full.get("icu_variability_index"), errors="coerce")
    polarisation = pd.to_numeric(df_full.get("polarization_index"), errors="coerce")
    decoupling_signed = decoupling_raw
    decoupling_abs = decoupling_raw.abs()
    if_values = pd.to_numeric(df_full.get("icu_intensity"), errors="coerce")
    # normalize legacy intensity values (sometimes stored as %)
    if if_values is not None and not if_values.dropna().empty and if_values.max() > 2:
        if_values = if_values / 100
    moving_time = pd.to_numeric(df_full.get("moving_time"), errors="coerce")

    # High-intensity days: distinct local days with >= 20 kJ above FTP, read from
    # start_date_local as compute_external_load_context does. A row with no date
    # counts on its own, as before; no date column keeps the old per-activity count.
    high_intensity_days = _safe_count(joules, 20000)
    if joules is not None and "start_date_local" in df_full.columns:
        try:
            hi_dates = pd.to_datetime(df_full["start_date_local"], errors="coerce")
            if getattr(hi_dates.dt, "tz", None) is not None:
                hi_dates = hi_dates.dt.tz_localize(None)
            hi_dates = hi_dates[joules >= 20000].dt.normalize()
            high_intensity_days = int(hi_dates.dropna().nunique() + hi_dates.isna().sum())
        except Exception:
            pass

    depletion_pct = None
    if w_prime is not None and depletion is not None:
        depletion_pct = (depletion / w_prime.replace(0, pd.NA)).clip(upper=1.5)

    # ---------------------------------------------
    # W′ utilization divergence (physiological)
    # ---------------------------------------------

    divergence = None

    if depletion_pct is not None and not depletion_pct.dropna().empty:

        mean_dep = depletion_pct.dropna().mean()

        # expected endurance baseline
        expected = 0.30

        divergence = float(mean_dep - expected)

        debug(
            context,
            "[T3][W′] Utilization divergence",
            f"{divergence:.3f}",
            f"(mean_dep={mean_dep:.3f}, baseline={expected})"
        )


    # --------------------------------------------------
    # ISDM durability classification
    # Preserve existing JSON contract.
    # Raw magnitude remains reported, but state uses signed
    # decoupling and requires repeated evidence.
    # --------------------------------------------------

    mean_signed = _safe_mean(decoupling_signed)
    mean_abs = _safe_mean(decoupling_abs)

    positive_high_drift_sessions = _safe_count(
        decoupling_signed,
        5.0
    ) or 0

    valid_decoupling_sessions = int(
        decoupling_signed.notna().sum()
    ) if isinstance(decoupling_signed, pd.Series) else 0

    durability_state = None

    if mean_signed is not None:

        # Substantial mean positive drift remains meaningful.
        if mean_signed > 10:
            durability_state = "drifting"

        # Moderate drift requires repetition, not one noisy activity.
        elif (
            mean_signed > 5
            and positive_high_drift_sessions >= 2
            and valid_decoupling_sessions >= 3
        ):
            durability_state = "drifting"

        elif mean_signed < -5 and valid_decoupling_sessions >= 2:
            durability_state = "improving"

        elif mean_signed < 0:
            durability_state = "stable_improving"

        else:
            durability_state = "stable"

    weekly_result = {
        "anaerobic_repeatability": {
            "max_depletion_pct_7d": _safe_max(depletion_pct),
            "mean_depletion_pct_7d": _safe_mean(depletion_pct),
            "moderate_depletion_sessions_7d": _safe_count(depletion_pct, 0.5),
            "high_depletion_sessions_7d": _safe_count(depletion_pct, 0.6),
            "total_joules_above_ftp_7d": _safe_sum(joules),
        },
        "model_diagnostics": {
            "w_prime_divergence_7d": divergence,
        },

        "durability": {
            "state": durability_state,
            "mean_decoupling_7d": mean_abs,
            #"mean_decoupling_signed_7d": mean_signed,

            "max_decoupling_7d": _safe_max(decoupling_abs),
            "high_drift_sessions_7d": _safe_count(decoupling_abs, 5.0),
            "long_sessions_7d": _safe_count(moving_time, 7200),
        },
        "neural_density": {
            "rolling_joules_above_ftp_7d": _safe_sum(joules),
            "high_intensity_days_7d": high_intensity_days,
            "mean_if_7d": _safe_mean(if_values),

            "mean_efficiency_factor_7d": _safe_mean(efficiency),
            "mean_variability_index_7d": _safe_mean(variability),
        }
    }

    # -----------------------------------------------------------
    # T3 CONTRACT DEBUG — WEEKLY
    # -----------------------------------------------------------

    wdrm = weekly_result["anaerobic_repeatability"]
    isdm = weekly_result["durability"]
    ndli = weekly_result["neural_density"]

    debug(context, "[T3][WDRM] Anaerobic Repeatability (7d)",
        f"max_dep_pct={wdrm['max_depletion_pct_7d']}",
        f"mean_dep_pct={wdrm['mean_depletion_pct_7d']}",
        f"high_dep_sessions={wdrm['high_depletion_sessions_7d']}",
        f"joules_above_ftp={wdrm['total_joules_above_ftp_7d']}")

    debug(context, "[T3][ISDM] Durability (7d)",
        f"mean_decoupling={isdm['mean_decoupling_7d']}",
        f"max_decoupling={isdm['max_decoupling_7d']}",
        f"high_drift_sessions={isdm['high_drift_sessions_7d']}",
        f"long_sessions={isdm['long_sessions_7d']}")

    debug(context, "[T3][NDLI] Neural Density (7d)",
        f"rolling_joules={ndli['rolling_joules_above_ftp_7d']}",
        f"high_intensity_days={ndli['high_intensity_days_7d']}",
        f"mean_if={ndli['mean_if_7d']}")

    return weekly_result


# ===========================================================
# SEASON (90-DAY LIGHT + WEEKLY OVERLAY)
# ===========================================================

def _compute_season(context, df_light, df_full):

    if df_light is None or df_light.empty:
        debug(context, "[T3] Season: No LIGHT data")
        return _empty_season()

    debug(context, f"[T3] Season LIGHT rows: {len(df_light)}")

    # -------- Chronic 90d State --------

    # rolling CP model vs athlete profile W′
    rolling_w_prime = pd.to_numeric(df_light.get("icu_rolling_w_prime"), errors="coerce")
    athlete_w_prime = pd.to_numeric(df_light.get("icu_w_prime"), errors="coerce")

    # ensure Series
    if not isinstance(rolling_w_prime, pd.Series):
        rolling_w_prime = pd.Series([rolling_w_prime] * len(df_light))

    if not isinstance(athlete_w_prime, pd.Series):
        athlete_w_prime = pd.Series([athlete_w_prime] * len(df_light))

    depletion = pd.to_numeric(df_light.get("icu_max_wbal_depletion"), errors="coerce")

    if not isinstance(depletion, pd.Series):
        depletion = pd.Series([depletion] * len(df_light))

    joules = pd.to_numeric(df_light.get("icu_joules_above_ftp"), errors="coerce")
    decoupling = pd.to_numeric(df_light.get("decoupling"), errors="coerce")

    if_values = pd.to_numeric(
        df_light.get("icu_intensity", df_light.get("IF")),
        errors="coerce"
    )

    # normalize legacy IF values
    if if_values is not None and if_values.max() > 2:
        if_values = if_values / 100

    training_load = pd.to_numeric(df_light.get("icu_training_load"), errors="coerce")
    efficiency = pd.to_numeric(df_light.get("icu_efficiency_factor"), errors="coerce")
    variability = pd.to_numeric(df_light.get("icu_variability_index"), errors="coerce")
    polarisation = pd.to_numeric(df_light.get("polarization_index"), errors="coerce")

    # -----------------------------
    # W′ depletion %
    # -----------------------------

    depletion_pct = None
    if rolling_w_prime is not None and depletion is not None:
        depletion_pct = (depletion / rolling_w_prime.replace(0, pd.NA)).clip(upper=1.5)

    # -----------------------------
    # W′ model divergence (90d)
    # -----------------------------

    divergence_90d = None

    if rolling_w_prime is not None and athlete_w_prime is not None:

        rolling_clean = rolling_w_prime.replace(0, pd.NA)
        athlete_clean = athlete_w_prime.replace(0, pd.NA)

        valid_mask = rolling_clean.notna() & athlete_clean.notna()

        if valid_mask.any():

            mean_rolling = rolling_clean[valid_mask].mean()
            mean_athlete = athlete_clean[valid_mask].mean()

            if pd.notna(mean_athlete) and mean_athlete != 0:

                divergence_90d = float((mean_rolling - mean_athlete) / mean_athlete)

                # clamp extreme outliers
                divergence_90d = max(min(divergence_90d, 1.0), -1.0)

                debug(
                    context,
                    "[T3][W′] Model divergence (90d)",
                    f"{divergence_90d:.3f}",
                    f"(rolling={mean_rolling:.0f}, athlete={mean_athlete:.0f})"
                )

    model_diag = {}

    if divergence_90d is not None:
        model_diag["w_prime_divergence_90d"] = divergence_90d

    decoupling_signed = decoupling
    decoupling_abs = decoupling.abs()

    mean_signed = _safe_mean(decoupling_signed)
    mean_abs = _safe_mean(decoupling_abs)

    positive_high_drift_sessions_90d = _safe_count(
        decoupling_signed,
        5.0
    ) or 0

    valid_decoupling_sessions_90d = int(
        decoupling_signed.notna().sum()
    ) if isinstance(decoupling_signed, pd.Series) else 0

    durability_state_90d = None

    if mean_signed is not None:

        if mean_signed > 8:
            durability_state_90d = "drifting"

        elif (
            mean_signed > 5
            and positive_high_drift_sessions_90d >= 3
            and valid_decoupling_sessions_90d >= 5
        ):
            durability_state_90d = "drifting"

        elif mean_signed < -4 and valid_decoupling_sessions_90d >= 3:
            durability_state_90d = "improving"

        elif mean_signed < 0:
            durability_state_90d = "stable_improving"

        else:
            durability_state_90d = "stable"

    chronic = {
        "anaerobic_repeatability": {
            "mean_depletion_pct_90d": _safe_mean(depletion_pct),
            "max_depletion_pct_90d": _safe_max(depletion_pct),
            "moderate_depletion_sessions_90d": _safe_count(depletion_pct, 0.5),
            "high_depletion_sessions_90d": _safe_count(depletion_pct, 0.6),
            "total_joules_above_ftp_90d": _safe_sum(joules),
        },

        "model_diagnostics": model_diag,

        "durability": {
            "state": durability_state_90d,
            "mean_decoupling_90d": mean_abs,
            #"mean_decoupling_signed_90d": mean_signed,

            "max_decoupling_90d": _safe_max(decoupling_abs),
            "high_drift_sessions_90d": _safe_count(decoupling_abs, 5.0),
        },

        "neural_density": {
            "high_intensity_sessions_90d": _safe_count(joules, 20000),
            "mean_if_90d": _safe_mean(if_values),
            "mean_training_load_90d": _safe_mean(training_load),

            "mean_efficiency_factor_90d": _safe_mean(efficiency),
            "mean_variability_index_90d": _safe_mean(variability),
        }
    }

    # -------- Acute Overlay (full fidelity weekly) --------

    if df_full is not None and not df_full.empty:
        acute_overlay = _compute_weekly(context, df_full)
    else:
        acute_overlay = _empty_weekly()

    # -----------------------------------------------------------
    # T3 CONTRACT DEBUG — SEASON (CHRONIC 90D)
    # -----------------------------------------------------------

    wdrm_c = chronic["anaerobic_repeatability"]
    isdm_c = chronic["durability"]
    ndli_c = chronic["neural_density"]

    debug(context, "[T3][SEASON][WDRM] Chronic Anaerobic Repeatability (90d)",
        f"mean_dep_pct={wdrm_c['mean_depletion_pct_90d']}",
        f"max_dep_pct={wdrm_c['max_depletion_pct_90d']}",
        f"moderate_dep_sessions={wdrm_c['moderate_depletion_sessions_90d']}",
        f"high_dep_sessions={wdrm_c['high_depletion_sessions_90d']}",
        f"total_joules_above_ftp={wdrm_c['total_joules_above_ftp_90d']}")

    debug(context, "[T3][SEASON][ISDM] Chronic Durability (90d)",
        f"mean_decoupling={isdm_c['mean_decoupling_90d']}",
        f"max_decoupling={isdm_c['max_decoupling_90d']}",
        f"high_drift_sessions={isdm_c['high_drift_sessions_90d']}")

    debug(context, "[T3][SEASON][NDLI] Chronic Neural Density (90d)",
        f"high_intensity_sessions={ndli_c['high_intensity_sessions_90d']}",
        f"mean_if={ndli_c['mean_if_90d']}",
        f"mean_training_load={ndli_c['mean_training_load_90d']}")

    # -----------------------------------------------------------
    # Acute vs Chronic Delta Debug
    # -----------------------------------------------------------

    if acute_overlay:

        wdrm_a = acute_overlay["anaerobic_repeatability"]
        isdm_a = acute_overlay["durability"]

        # --- W′ (valid numeric comparison) ---
        acute_mean_dep = wdrm_a.get("mean_depletion_pct_7d")
        chronic_mean_dep = wdrm_c.get("mean_depletion_pct_90d")

        dep_ratio = None
        if acute_mean_dep is not None and chronic_mean_dep not in (None, 0):
            dep_ratio = acute_mean_dep / chronic_mean_dep

        # --- DURABILITY (state is the signal) ---
        acute_state = isdm_a.get("state")
        chronic_state = isdm_c.get("state")

        # optional: magnitude context (NOT interpretation)
        acute_stability = isdm_a.get("stability")
        chronic_stability = isdm_c.get("stability")

        stability_ratio = None
        if acute_stability is not None and chronic_stability not in (None, 0):
            stability_ratio = acute_stability / chronic_stability

        debug(
            context,
            "[T3][SEASON][DELTA] Acute vs Chronic",
            f"dep_ratio={dep_ratio}",
            f"acute_state={acute_state}",
            f"chronic_state={chronic_state}",
            f"stability_ratio={stability_ratio}",
        )

    return {
        "chronic_state": chronic,
        "acute_overlay": acute_overlay
    }

def compute_carb_demand_from_sessions(context, model):
    """
    Aligns with IOC/ACSM duration-based fueling
    Uses DAILY demand (not multi-day accumulation)
    """

    df = context.get("_df_scope_full")
    if df is None or df.empty:
        return None

    # --------------------------------------------------
    # PREP
    # --------------------------------------------------
    df = df.sort_values("start_date_local").copy()

    def normalize_intensity(x):
        if x is None:
            return 0
        return x / 100 if x > 2 else x

    df["intensity"] = df["icu_intensity"].apply(normalize_intensity)

    # remove low-intensity non-glycogen work
    df = df[df["intensity"] >= 0.5]

    if df.empty:
        return None

    # --------------------------------------------------
    # DAILY AGGREGATION
    # --------------------------------------------------
    df["date"] = df["start_date_local"].dt.date

    daily = df.groupby("date").apply(
        lambda d: pd.Series({
            "moving_time": d["moving_time"].sum(),
            "weighted_intensity": (d["moving_time"] * d["intensity"]).sum()
        })
    ).sort_index()

    # --------------------------------------------------
    # WINDOW SELECTION
    # --------------------------------------------------
    if len(daily) >= 5:
        daily = daily.tail(7)
    else:
        daily = daily.tail(3)

    if daily.empty:
        return None

    # --------------------------------------------------
    # DAILY NORMALISATION (CRITICAL FIX)
    # --------------------------------------------------
    total_seconds = daily["moving_time"].sum()
    num_days = len(daily)

    if total_seconds == 0 or num_days == 0:
        return None

    avg_hours_per_day = (total_seconds / 3600) / num_days

    weighted_intensity = daily["weighted_intensity"].sum()
    avg_intensity = weighted_intensity / total_seconds

    # --------------------------------------------------
    # CARB MODEL (FROM CONFIG)
    # --------------------------------------------------
    carb_model = model.get("carbohydrates", {})
    bands = carb_model.get("duration_bands", [])

    carbs = None
    for band in bands:
        if avg_hours_per_day <= band["max_hours"]:
            carbs = band["gkg"]
            break

    if carbs is None:
        return None

    # --------------------------------------------------
    # INTENSITY ADJUSTMENT
    # --------------------------------------------------
    adj = carb_model.get("intensity_adjustment", {})

    if avg_intensity > adj.get("high_if", {}).get("threshold", 0.85):
        carbs += adj.get("high_if", {}).get("delta", 0.5)

    elif avg_intensity < adj.get("low_if", {}).get("threshold", 0.65):
        carbs += adj.get("low_if", {}).get("delta", -0.5)

    # --------------------------------------------------
    # CLAMP
    # --------------------------------------------------
    bounds = carb_model.get("bounds", {})
    carbs = max(bounds.get("min", 3.0), min(carbs, bounds.get("max", 10.0)))

    return round(carbs, 2)


def _completed_wellness_days(context, daily):
    """
    Return completed wellness days only.

    Today's nutrition data may still be incomplete and must not
    influence rolling nutrition classification.
    """

    if daily is None or daily.empty:
        return daily

    athlete_today = context.get("athlete_today")

    if athlete_today is None:
        # Defensive fallback; normal report execution supplies athlete_today.
        athlete_today = pd.Timestamp.now(tz="UTC")

    today = pd.Timestamp(athlete_today).tz_localize(None).date()

    if "date" in daily.columns:
        wellness_dates = pd.to_datetime(
            daily["date"],
            errors="coerce"
        ).dt.date
    else:
        wellness_dates = pd.Series(
            pd.to_datetime(
                daily.index,
                errors="coerce"
            ).date,
            index=daily.index
        )

    return daily.loc[wellness_dates < today].sort_index()


def compute_nutrition_demand(context):

    debug(context, "[T3][NUTRITION] Starting demand model")

    model = COACH_PROFILE.get("nutrition_demand_model", {})

    daily = _completed_wellness_days(
        context,
        context.get("wellness")
    )

    if daily is None or daily.empty:
        return

    daily = daily.tail(7)

    valid_days = daily[
        daily["carbohydrates"].notna() &
        daily["protein"].notna() &
        daily["fatTotal"].notna()
    ]

    if len(valid_days) < 3:
        return

    carb_model = model.get("carbohydrates", {})
    protein_model = model.get("protein", {})
    fat_model = model.get("fat", {})
    load_model = model.get("load_classification", {})

    wellness = context.get("wellness_summary", {}) or {}
    training_state = context.get("training_state", {}) or {}

    ctl = wellness.get("ctl")
    atl = wellness.get("atl")
    fatigue_state = training_state.get("load_recovery_state")

    carbs_req = compute_carb_demand_from_sessions(context, model)
    protein_req = protein_model.get("baseline")

    if fatigue_state in ("adaptation_pressure", "maladaptation_risk"):
        protein_req = protein_model.get("elevated_recovery", protein_req)

    fat_req = fat_model.get("baseline")

    debug(context, f"[T3][NUTRITION] model_keys={list(COACH_PROFILE.keys())}")
    debug(context, f"[T3][NUTRITION] model_loaded={bool(model)}")
    debug(context, f"[T3][NUTRITION] carb_model={carb_model}")


    # --------------------------------------------------
    # Output
    # --------------------------------------------------
    demand = {
        "carbs_gkg_required": carbs_req,
        "protein_gkg_required": protein_req,
        "fat_gkg_target": fat_req,
        "recovery_state": fatigue_state
    }

    context["nutrition_demand"] = demand

    debug(
        context,
        "[T3][NUTRITION] Demand",
        f"carbs={carbs_req}",
        f"protein={protein_req}",
        f"fat={fat_req}"
    )

    return demand

def compute_nutrition_balance(context):

    debug(context, "[T3][NUTRITION] Evaluating balance")

    demand = context.get("nutrition_demand") or {}
    daily = _completed_wellness_days(
        context,
        context.get("wellness")
    )

    if daily is None or daily.empty:
        context["nutrition_balance"] = {
            "status": "no_data",
            "confidence": "none"
        }
        return

    daily = daily.tail(7)  # completed days only

    weight = (context.get("athlete") or {}).get("icu_weight")

    debug(context, f"[T3][NUTRITION] weight={weight}")

    # -----------------------------
    # Validate inputs
    # -----------------------------
    if not demand:
        context["nutrition_balance"] = {
            "status": "unknown",
            "confidence": "none"
        }
        return

    if daily is None or daily.empty:
        context["nutrition_balance"] = {
            "status": "no_data",
            "confidence": "none"
        }
        return

    if weight is None or weight <= 0:
        context["nutrition_balance"] = {
            "status": "invalid_input",
            "confidence": "none"
        }
        return

    # -----------------------------
    # Build valid rolling window (pandas)
    # -----------------------------
    valid_days = daily[
        daily["carbohydrates"].notna() &
        daily["protein"].notna() &
        daily["fatTotal"].notna()
    ]

    debug(context, f"[T3][NUTRITION] total_days={len(daily)}")
    debug(context, f"[T3][NUTRITION] valid_days={len(valid_days)}")

    if valid_days.empty:
        context["nutrition_balance"] = {
            "status": "no_data",
            "confidence": "none"
        }
        return

    window = valid_days.tail(3)

    debug(context, f"[T3][NUTRITION] window_days={len(window)}")

    if len(window) < 3:
        context["nutrition_balance"] = {
            "status": "insufficient_data",
            "confidence": "low"
        }
        return

    # -----------------------------
    # Demand values (no defaults)
    # -----------------------------
    carbs_req = demand.get("carbs_gkg_required")
    protein_req = demand.get("protein_gkg_required")
    fat_req = demand.get("fat_gkg_target")

    if carbs_req is None or protein_req is None:
        context["nutrition_balance"] = {
            "status": "invalid_input",
            "confidence": "none"
        }
        return

    # -----------------------------
    # Rolling averages (g/kg)
    # -----------------------------
    carbs_gkg = window["carbohydrates"].mean() / weight
    protein_gkg = window["protein"].mean() / weight
    fat_gkg = window["fatTotal"].mean() / weight

    carbs_delta = carbs_gkg - carbs_req
    protein_delta = protein_gkg - protein_req
    fat_delta = fat_gkg - fat_req

    # -----------------------------
    # Carbohydrate classification
    # -----------------------------
    status = "balanced"

    if carbs_delta < -3:
        status = "severely_underfuelled"
    elif carbs_delta < -1:
        status = "underfuelled"
    elif carbs_delta > 1.5:
        status = "overfuelled"

    # Protein is a separate signal and must not change
    # the carbohydrate availability classification.
    protein_status = "on_target"

    if protein_delta < -0.3:
        protein_status = "below_target"
    elif protein_delta > 0.5:
        protein_status = "above_target"

    if len(valid_days) >= 5:
        confidence = "high"
    elif len(valid_days) >= 3:
        confidence = "moderate"
    else:
        confidence = "low"

    balance = {
        "carbs_gkg_actual": round(carbs_gkg, 2),
        "protein_gkg_actual": round(protein_gkg, 2),
        "fat_gkg_actual": round(fat_gkg, 2),

        "carbs_delta": round(carbs_delta, 2),
        "protein_delta": round(protein_delta, 2),
        "fat_delta": round(fat_delta, 2),

        "status": status,
        "protein_status": protein_status,
        "confidence": confidence
    }

    context["nutrition_balance"] = balance

    debug(
        context,
        "[T3][NUTRITION] Balance",
        f"status={status}",
        f"conf={confidence}"
    )

    return


def interpret_training_state(context):

    # Synthesizes Tier-3 metrics into athlete-facing decisions.

    pi = context.get("performance_intelligence", {})

    # weekly + season compatibility
    if "acute" in pi:
        pi = pi["acute"]
    elif "acute_overlay" in pi:
        pi = pi["acute_overlay"]

    future = context.get("future_forecast", {})
    wellness = context.get("wellness_summary", {})

    phase = (
        context.get("current_phase")
        or context.get("phase_detected")
        or (context.get("phases", [{}])[-1].get("phase") if context.get("phases") else None)
    )

    # --------------------------------------------------
    # Pull signals
    # --------------------------------------------------

    wdrm = (pi.get("anaerobic_repeatability") or {}).get("mean_depletion_pct_7d")
    durability_state = (pi.get("durability") or {}).get("state")
    neural = (pi.get("neural_density") or {}).get("rolling_joules_above_ftp_7d")

    tsb_class = future.get("fatigue_class")
    recovery_index = wellness.get("recovery_index")

    autonomic_ratio = wellness.get("hrv_ratio")
    atl = wellness.get("atl") or wellness.get("ATL")
    ctl = wellness.get("ctl") or wellness.get("CTL")

    # convert Series → scalar if needed
    try:
        if hasattr(atl, "iloc"):
            atl = float(atl.iloc[-1])
        if hasattr(ctl, "iloc"):
            ctl = float(ctl.iloc[-1])
    except Exception:
        pass

    # --------------------------------------------------
    # TSB (hard fatigue signal)
    # --------------------------------------------------

    tsb = None
    try:
        tsb = context.get("tsb") or context.get("TSB") or future.get("tsb")
        if hasattr(tsb, "iloc"):
            tsb = float(tsb.iloc[-1])
        elif tsb is not None:
            tsb = float(tsb)
    except Exception:
        tsb = None

    debug(context, f"[T3-STATE] signals → autonomic={autonomic_ratio}, ATL={atl}, CTL={ctl}, TSB={tsb}")

    # --------------------------------------------------
    # Load vs Recovery detection (TSB governed)
    # --------------------------------------------------

    load_recovery_state = "balanced"
    load_pressure = None

    if atl is not None and ctl is not None:
        load_pressure = atl - ctl

    # --- HARD GOVERNOR (TSB dominates) ---
    if tsb is not None:

        if tsb <= -30:
            load_recovery_state = "maladaptation_risk"

        elif tsb <= -20:
            load_recovery_state = "functional_overreach"

        elif tsb <= -10:
            load_recovery_state = "load_pressure"

        elif tsb >= 10:
            load_recovery_state = "fresh"

    # --- Secondary: autonomic + load interaction ---
    elif autonomic_ratio is not None and load_pressure is not None:

        if load_pressure <= 0:
            load_recovery_state = "balanced"

        elif autonomic_ratio < 0.90 and load_pressure > 10:
            load_recovery_state = "maladaptation_risk"

        elif autonomic_ratio < 0.95 and load_pressure > 5:
            load_recovery_state = "adaptation_pressure"

        elif autonomic_ratio >= 1.05 and load_pressure > 5:
            load_recovery_state = "productive_load"

    # --------------------------------------------------
    # VALIDATION GATE (ACWR + durability)
    # --------------------------------------------------

    acwr = context.get("acwr")

    if load_recovery_state == "maladaptation_risk":

        if (
            acwr is not None and 0.8 <= acwr <= 1.3
            and durability_state in ("stable", "stable_improving")
        ):
            load_recovery_state = "functional_overreach"

    # --------------------------------------------------
    # HRV sanity override
    # --------------------------------------------------

    if autonomic_ratio is not None:

        if autonomic_ratio >= 1.0 and load_recovery_state == "maladaptation_risk":
            load_recovery_state = "functional_overreach"

    # --------------------------------------------------
    # EXTERNAL LOAD CONTEXT (HEAT / ENVIRONMENT)
    # --------------------------------------------------

    external = context.get("performance_intelligence", {}).get("external_load_context", {})

    heat_load = external.get("heat_load_index_7d")
    heat_max = (external.get("exposure") or {}).get("heat_max")
    thermal_source = external.get("thermal_source")

    # --- Heat strain adjustment (ONLY valid external stressor) ---
    # Current heat strain needs a hot ride (score > 1.0, i.e. device temp
    # > 23 °C) in the 72 h before the report end. A hot ride earlier in the
    # window is past context only. Without per-ride dates, no flag.
    heat_recency = context.get("_heat_recency") or {}
    recent_hot_rides = heat_recency.get("recent_hot_rides") or 0
    older_hot_rides = heat_recency.get("older_hot_rides") or 0
    # CORE sensor rides (CORE's own scale): a heat session inside the limits
    # in the last 72 h adds the readiness note only; the state steps up only
    # when CORE's limits were passed in the last 72 h.
    recent_core_heat_sessions = heat_recency.get("recent_core_heat_sessions") or 0
    recent_core_beyond_limits = heat_recency.get("recent_core_beyond_limits") or 0

    heat_flag = False

    if heat_max is not None and heat_max > 1.0 and recent_hot_rides > 0:
        heat_flag = True

    if recent_core_beyond_limits > 0:
        heat_flag = True

    heat_past_note = (not heat_flag) and older_hot_rides > 0

    debug(
        context,
        "[T3-STATE] heat",
        f"heat_max={heat_max}",
        f"heat_load={heat_load}",
        f"recent_hot_rides={recent_hot_rides}",
        f"older_hot_rides={older_hot_rides}",
        f"recent_core_sessions={recent_core_heat_sessions}",
        f"recent_core_beyond_limits={recent_core_beyond_limits}",
        f"heat_flag={heat_flag}",
        f"past_note={heat_past_note}"
    )

    # Apply constraint (does NOT override TSB governor)
    if heat_flag:

        # escalate recovery demand by one level (bounded)
        if load_recovery_state == "productive_load":
            load_recovery_state = "adaptation_pressure"

        elif load_recovery_state == "adaptation_pressure":
            load_recovery_state = "load_pressure"

        # add physiological context
        heat_context_note = True
    else:
        # A CORE heat session inside the limits in the last 72 h: note only.
        heat_context_note = recent_core_heat_sessions > 0

    # --------------------------------------------------
    # Adaptation context
    # --------------------------------------------------

    adapting = "Adaptation signals are stable."

    # Anaerobic signal (still valid)
    if wdrm and wdrm > 0.6:
        adapting = "High anaerobic stimulus detected — adaptation likely but recovery important."

    # Durability (USE STATE — NOT RAW VALUE)

    if durability_state == "drifting":
        adapting = "Durability strain rising — aerobic consolidation advised."

    elif durability_state == "improving":
        adapting = "Efficiency improving under load — strong aerobic adaptation."

    elif durability_state == "stable_improving":
        adapting = "Efficiency stable or improving under load."

    elif durability_state == "stable":
        adapting = "Durability stable — cardiovascular drift controlled."

    # --------------------------------------------------
    # Decision Engine
    # --------------------------------------------------

    if load_recovery_state == "maladaptation_risk":

        state_label = "Recovery Deficit"
        readiness = "Recovery is not keeping up with current training load."
        recommendation = "Reduce load and prioritise recovery"
        next_session = "Recovery ride or full rest"

    elif load_recovery_state == "functional_overreach":

        state_label = "High Load"
        readiness = "Training load is very high but still within functional limits."
        recommendation = "Prioritise recovery to absorb load"
        next_session = "Endurance or recovery session"

    elif load_recovery_state == "load_pressure":

        state_label = "Load Pressure"
        readiness = "Training load is high with accumulating fatigue."
        recommendation = "Stabilise load and prioritise recovery"
        next_session = "Endurance or recovery session"

    elif load_recovery_state == "adaptation_pressure":

        state_label = "Adaptation Pressure"
        readiness = "Training load is elevated and approaching recovery limits."
        recommendation = "Hold load and consolidate adaptation"
        next_session = "Moderate endurance or controlled intensity"

    elif load_recovery_state == "productive_load":

        state_label = "Productive Load"
        readiness = "Training load is being absorbed effectively."
        recommendation = "Continue load progression"
        next_session = "Execute planned structured session"

    else:

        state_label = "Stable"
        readiness = "Training load and recovery are balanced."
        recommendation = "Maintain training structure"
        next_session = "Planned structured session"

    # --------------------------------------------------
    # Freshness overlay
    # --------------------------------------------------

    if tsb_class == "overreached" or (recovery_index and recovery_index < 0.8):
        readiness += " Acute fatigue is currently elevated."

    elif tsb_class in ("fresh", "transition"):
        readiness += " Freshness is currently high."

    # --------------------------------------------------
    # HEAT ADJUSTMENT (EXECUTION LAYER — FINAL CONTROL)
    # --------------------------------------------------

    if heat_flag:

        # Highest fatigue state → tighten to full recovery bias
        if load_recovery_state == "maladaptation_risk":

            next_session = "Full rest or very light recovery (heat-adjusted)"

        # Mid states → reduce intensity
        elif load_recovery_state in ("load_pressure", "adaptation_pressure"):

            recommendation = "Prioritise aerobic work and manage heat stress"
            next_session = "Low-intensity aerobic session (heat-adjusted)"

        # Load accepting → constrain progression
        elif load_recovery_state == "productive_load":

            recommendation = "Progress load cautiously due to heat stress"
            next_session = "Controlled endurance or reduced-intensity intervals"

    # --------------------------------------------------
    # HEAT CONTEXT (INTERPRETATION ONLY)
    # --------------------------------------------------

    if heat_context_note:
        readiness += " Environmental heat strain is elevating cardiovascular load."

    # Older heat in the window: past-tense context only, never current strain.
    elif heat_past_note:
        readiness += " Recent heat exposure earlier this week; no hot ride in the last 72 hours."

    # --------------------------------------------------
    # Operational coaching mode (2-state governance)
    # --------------------------------------------------

    operational_state = (
        "recovery_priority"
        if load_recovery_state in ("maladaptation_risk", "functional_overreach", "adaptation_pressure", "load_pressure")
        else "load_accepting"
    )

    operational_state_context = {
        "framework": "Autonomic–Load Interaction Model",
        "model_basis": "Operational coaching mode derived from autonomic recovery and training load interaction.",
        "signals_used": {
            "hrv_ratio": autonomic_ratio,
            "atl": atl,
            "ctl": ctl,
            "tsb": tsb,
            "load_pressure": load_pressure
        },
        "load_recovery_state": load_recovery_state,
        "operational_state": operational_state,
        "decision_logic": (
            "recovery_priority when fatigue or load exceeds recovery capacity; "
            "load_accepting when athlete is absorbing load effectively"
        )
    }

    context["operational_state"] = operational_state
    context["operational_state_context"] = operational_state_context

    debug(context, f"[T3-STATE] operational_state → {operational_state}")

    # --------------------------------------------------
    # Confidence
    # --------------------------------------------------

    confidence = "moderate"
    if tsb_class and recovery_index:
        confidence = "high"

    return {
        "state_label": state_label,
        "readiness": readiness,
        "adaptation": adapting,
        "recommendation": recommendation,
        "next_session": next_session,
        "confidence": confidence,
        "phase_context": phase,
        "signals": {
            "hrv_ratio": autonomic_ratio,
            "atl": atl,
            "ctl": ctl,
            "tsb": tsb
        },
        "load_recovery_state": load_recovery_state,
        "operational_state": operational_state,
        "operational_state_context": operational_state_context
    }


def compute_external_load_context(context, df_full):
    """
    Tier-3 — External Load Context (SCIENCE-ALIGNED)

    Purpose:
        Quantify TRUE external environmental stress (heat),
        while treating terrain as contextual (not load).

    Principles:
        - Heat = independent physiological stressor (validated)
        - Terrain = already captured in power/load → NOT a load metric
        - Efficiency drift = bridge between external → internal response

    Heat is the only independent environmental stressor here; the 18 / 23 °C cut-offs are applied to the device temperature (see the note at the ambient-temp fallback below for why).
    Elevation/terrain does not add separate “load” because its metabolic cost is already captured in power/TSS; treating it as additional load double-counts stress.
    Terrain instead acts as a **modifier**, influencing internal response (e.g., HR–power decoupling, efficiency drift), not external load itself.
    The correct model is therefore: **heat = external load driver**, **terrain = contextual constraint**, **efficiency/HR response = physiological mediator of both**.

    Output:
        context["performance_intelligence"]["external_load_context"]
    """

    if df_full is None or getattr(df_full, "empty", True):
        return {}

    # --------------------------------------------------
    # SAFE NUMERIC EXTRACTION
    # --------------------------------------------------

    def _num(series):
        return pd.to_numeric(series, errors="coerce") if series is not None else None

    altitude_gain = _num(df_full.get("total_elevation_gain"))
    distance = _num(df_full.get("distance"))
    moving_time = _num(df_full.get("moving_time"))
    power = _num(df_full.get("average_watts"))
    hr = _num(df_full.get("average_heartrate"))
    temp = _num(df_full.get("average_temp"))

    if temp is None:
        temp = _num(df_full.get("temperature"))

    # Per-ride date, type and signed decoupling (same activity rows) for the
    # heat recency and heat-drift checks below.
    decoupling = _num(df_full.get("decoupling"))
    ride_types = df_full.get("type")

    ride_dates = pd.Series(pd.NaT, index=df_full.index)
    if "start_date_local" in df_full.columns:
        try:
            ride_dates = pd.to_datetime(df_full["start_date_local"], errors="coerce")
            if getattr(ride_dates.dt, "tz", None) is not None:
                ride_dates = ride_dates.dt.tz_localize(None)
        except Exception:
            ride_dates = pd.Series(pd.NaT, index=df_full.index)

    # --------------------------------------------------
    # DERIVED CONTEXT SIGNALS (NOT LOAD)
    # --------------------------------------------------

    # --- Terrain context (m/km) ---
    terrain_index = None
    if altitude_gain is not None and distance is not None:
        with np.errstate(divide="ignore", invalid="ignore"):
            terrain_index = altitude_gain / (distance / 1000.0)
        terrain_index = terrain_index.replace([np.inf, -np.inf], np.nan)

    # --- VAM (m/h) ---
    vam = None
    if altitude_gain is not None and moving_time is not None:
        with np.errstate(divide="ignore", invalid="ignore"):
            vam = altitude_gain / (moving_time / 3600.0)

    # --------------------------------------------------
    # THERMAL SIGNAL RESOLUTION (SCIENCE-ALIGNED)
    # --------------------------------------------------
    # Every ride, with or without a CORE sensor, is scored exactly as before
    # the CORE rules: ONE source for the window, the first of
    # HeatTrainingLoad, an activity heat_strain_index, the device temperature
    # that any ride carries; rides without that source are not scored.
    # A ride with a CORE record (montis_heat_core_max_c) is ALSO read on
    # CORE's own scale further down (the core_sensor block): both together.
    # The CORE figures are never mapped onto the 0-2 index.

    core_max_c = _num(df_full.get("montis_heat_core_max_c"))
    is_core = (
        core_max_c.notna() if core_max_c is not None
        else pd.Series(False, index=df_full.index)
    )

    # Highest priority first: the first source with a value wins the window.
    THERMAL_SOURCES = (
        ("heat_training_load", "high"),
        ("heat_strain", "medium"),
        ("ambient_temp", "contextual"),
    )

    def resolve_thermal_signal(df):

        # 1. HEAT TRAINING LOAD (PRIMARY SIGNAL): clipped 0-2; max unclipped.
        heat_training = _num(df.get("HeatTrainingLoad"))

        # 2. HEAT STRAIN INDEX (fallback): clipped 0-2; max unclipped.
        heat_strain = _num(df.get("heat_strain_index"))

        # 3. AMBIENT TEMP (last fallback)
        # Uses the head-unit sensor (average_temp), NOT modelled weather
        # temperature (judged unreliable; deliberately not used).
        # Score = (T - 18) / 5, clipped 0-2: 18 °C -> 0, 23 °C -> 1.
        # The 18 / 23 °C cut-offs match the ACSM WBGT risk-flag bands
        # (amber 18-23, red 23-28 °C WBGT; Armstrong et al., ACSM position
        # stand, MSSE 1996;28(12)).
        # They are kept on device temperature because, in sun, the sensor
        # reads above air temperature: it picks up solar / radiant load,
        # which WBGT's black-globe term also captures and air temperature
        # does not. It has no humidity (wet-bulb) term, so it is not WBGT
        # and the score stays "contextual" confidence.
        ambient = None
        if temp is not None:
            ambient = ((temp - 18.0) / (23.0 - 18.0)).clip(lower=0, upper=2)

        values = {
            "heat_training_load": (
                None if heat_training is None
                else (heat_training.clip(0, 2), heat_training)
            ),
            "heat_strain": (
                None if heat_strain is None
                else (heat_strain.clip(0, 2), heat_strain)
            ),
            "ambient_temp": None if ambient is None else (ambient, ambient),
        }

        series = pd.Series(np.nan, index=df.index, dtype=float)
        raw = pd.Series(np.nan, index=df.index, dtype=float)
        sources = pd.Series(None, index=df.index, dtype=object)

        source = None
        confidence = None

        for name, conf in THERMAL_SOURCES:
            pair = values.get(name)
            if pair is None:
                continue
            scored, unclipped = pair
            take = scored.notna()
            if take.any():
                series[take] = scored[take]
                raw[take] = unclipped[take]
                sources[take] = name
                source, confidence = name, conf
                break

        if source is None:
            return None, sources

        return {
            "series": series,
            "source": source,
            "confidence": confidence,
            "max": float(np.nanmax(raw))
        }, sources

    thermal, ride_sources = resolve_thermal_signal(df_full)

    heat_index = None
    thermal_source = None
    thermal_confidence = None
    heat_max = None

    if thermal:
        heat_index = thermal["series"]
        thermal_source = thermal["source"]
        thermal_confidence = thermal["confidence"]
        heat_max = thermal["max"]

    # --------------------------------------------------
    # INTERNAL RESPONSE LINK (EFFICIENCY DRIFT)
    # --------------------------------------------------

    efficiency_dev = None

    if power is not None and hr is not None:
        with np.errstate(divide="ignore", invalid="ignore"):
            efficiency = power / hr.replace(0, np.nan)

        if isinstance(efficiency, pd.Series):
            baseline = efficiency.rolling(5, min_periods=2).mean()
            efficiency_dev = efficiency - baseline

    # --------------------------------------------------
    # AGGREGATION (7D)
    # --------------------------------------------------

    def _safe_mean(x):
        if x is None:
            return None

        arr = np.asarray(x)

        if arr.size == 0 or np.isnan(arr).all():
            return None

        return float(np.nanmean(arr))

    heat_load = _safe_mean(heat_index)
    terrain_mean = _safe_mean(terrain_index)
    vam_mean = _safe_mean(vam)
    efficiency_bias = _safe_mean(efficiency_dev)

    # --------------------------------------------------
    # EXPOSURE (CRITICAL — DO NOT AVERAGE AWAY)
    # --------------------------------------------------

    def _safe_max(x):
        if x is None:
            return None

        arr = np.asarray(x)

        if arr.size == 0 or np.isnan(arr).all():
            return None

        return float(np.nanmax(arr))
    terrain_max = _safe_max(terrain_index)
    vam_max = _safe_max(vam)

    # --------------------------------------------------
    # NORMALISED HEAT LOAD (ONLY TRUE LOAD)
    # --------------------------------------------------

    def _scale(val, low, high):
        if val is None:
            return None
        return float(np.clip((val - low) / (high - low), 0, 2))

    # heat_index already scaled 0–2, but stabilise
    heat_score = _scale(heat_load, 0, 1.0)

    # --------------------------------------------------
    # CLASSIFICATION
    # --------------------------------------------------

    def _classify(v):
        if v is None:
            return "unknown"
        if v < 0.5:
            return "low"
        elif v < 1.0:
            return "moderate"
        else:
            return "high"

    classification = _classify(heat_score)

    # --------------------------------------------------
    # PER-RIDE HEAT EVIDENCE (RECENCY + DRIFT)
    # --------------------------------------------------
    # A "hot" ride scores > 1.0 (device temp > 23 °C on the ambient-temp
    # source). Current heat strain (readiness heat_flag) needs a hot ride in
    # the 72 h before the report end; older hot rides are past context only.
    # "heat_induced" drift needs the SAME hot ride, inside those 72 h, to show
    # decoupling above the engine's 5% drift line (as ISDM high_drift_sessions_7d, Friel).

    HEAT_HOT_SCORE = 1.0
    HEAT_RECENT_HOURS = 72
    DRIFT_THRESHOLD_PCT = 5.0

    # Report end = end of the athlete's today (the window ends today,
    # inclusive), or of an explicit user range end when that is earlier.
    report_day = context.get("athlete_today")
    if report_day is None:
        # Defensive fallback; normal report execution supplies athlete_today.
        report_day = pd.Timestamp.now()
    report_day = pd.Timestamp(report_day)
    if report_day.tzinfo is not None:
        report_day = report_day.tz_localize(None)
    report_day = report_day.normalize()

    range_end = (context.get("range") or {}).get("light_end")
    if range_end:
        try:
            range_day = pd.Timestamp(range_end)
            if range_day.tzinfo is not None:
                range_day = range_day.tz_localize(None)
            range_day = range_day.normalize()
            if range_day < report_day:
                report_day = range_day
        except Exception:
            pass

    report_end = report_day + pd.Timedelta(days=1)
    recent_from = report_end - pd.Timedelta(hours=HEAT_RECENT_HOURS)

    def _ride_val(series, i):
        if series is None:
            return None
        v = series.iloc[i]
        return None if pd.isna(v) else v

    def _fmt(v, nd=1):
        return round(float(v), nd) if v is not None else None

    hot_rides = 0
    recent_hot_rides = 0
    older_hot_rides = 0
    hot_rides_with_drift = 0
    recent_hot_rides_with_drift = 0

    for i in range(len(df_full)):
        ride_date = _ride_val(ride_dates, i)
        ride_score = _ride_val(heat_index, i)
        ride_drift = _ride_val(decoupling, i)

        is_hot = bool(ride_score is not None and ride_score > HEAT_HOT_SCORE)
        is_recent = bool(
            is_hot and ride_date is not None
            and recent_from <= ride_date < report_end
        )
        # Older only when dated before the window; a hot ride with no usable date is neither.
        is_older = bool(is_hot and ride_date is not None and ride_date < recent_from)
        has_drift = bool(
            is_hot and ride_drift is not None
            and ride_drift > DRIFT_THRESHOLD_PCT
        )
        # Heat-induced drift is acute: the hot, drifting ride must also be in the last 72 h.
        has_recent_drift = bool(has_drift and is_recent)

        hot_rides += int(is_hot)
        recent_hot_rides += int(is_recent)
        older_hot_rides += int(is_older)
        hot_rides_with_drift += int(has_drift)
        recent_hot_rides_with_drift += int(has_recent_drift)

        debug(
            context,
            "[T3][HEAT] ride",
            f"date={ride_date}",
            f"type={_ride_val(ride_types, i)}",
            f"temp={_fmt(_ride_val(temp, i))}",
            f"source={_ride_val(ride_sources, i)}",
            f"core_sensor={bool(is_core.iloc[i])}",
            f"score={_fmt(ride_score, 2)}",
            f"decoupling={_fmt(ride_drift)}",
            f"hot={is_hot}",
            f"recent={is_recent}",
            f"hot_drift={has_drift}"
        )

    # --------------------------------------------------
    # CORE SENSOR RIDES (CORE's own scale, never the 0-2 index)
    # --------------------------------------------------
    # 7-day window = the same rows as above. Recency = the same 72 h.
    # A CORE heat session inside the limits in the last 72 h adds the
    # readiness note only; the state steps up only when CORE's limits were
    # passed in the last 72 h. Heat-induced drift: the same ride reached
    # Heat Zone 3 or 4, started in the last 72 h, decoupling above 5%.
    core_cfg = CHEAT_SHEET["thresholds"]["HeatCore"]
    core_recent_from = report_end - pd.Timedelta(hours=core_cfg["recent_hours"])

    df_light = context.get("_df_light_90d")
    core_window = _core_heat_rides(df_full, core_cfg)
    core_light = _core_heat_rides_union(df_light, df_full, core_cfg)

    recent_core_heat_sessions = 0
    recent_core_beyond_limits = 0
    recent_core_rides_with_drift = 0

    for ride in core_window["rides"]:
        ride_date = ride["date"]
        is_recent = bool(
            ride_date is not None and core_recent_from <= ride_date < report_end
        )
        has_drift = bool(
            ride["reached_zone3"] and ride["decoupling"] is not None
            and ride["decoupling"] > DRIFT_THRESHOLD_PCT
        )
        recent_core_heat_sessions += int(is_recent and ride["core_session"])
        recent_core_beyond_limits += int(is_recent and ride["beyond_limits"])
        recent_core_rides_with_drift += int(is_recent and has_drift)

        debug(
            context,
            "[T3][HEAT] core ride",
            f"id={ride['id']}",
            f"date={ride_date}",
            f"core_max={ride['core_max_c']}",
            f"z3={ride['z3_secs']}",
            f"z4={ride['z4_secs']}",
            f"ge_39={ride['secs_ge_39_0']}",
            f"hsi_max={ride['hsi_max']}",
            f"decoupling={_fmt(ride['decoupling'])}",
            f"core_session={ride['core_session']}",
            f"beyond_limits={ride['beyond_limits']}",
            f"recent={is_recent}",
            f"heat_drift={is_recent and has_drift}"
        )

    has_core_rides = bool(
        core_window["rides"] or core_window["not_read"]
        or core_light["rides"] or core_light["not_read"]
    )

    # Last heat session (CORE's rule) over the whole light list.
    last_heat_session = None
    for ride in core_light["rides"]:
        if not ride["core_session"]:
            continue
        if ride["date"] is None or ride["date"] >= report_end:
            continue
        if last_heat_session is None or ride["date"] > last_heat_session:
            last_heat_session = ride["date"]

    core_sensor = None
    heat_exposure_90d = None

    if has_core_rides:
        window_summary = _core_heat_summary(core_window["rides"])
        core_sensor = {
            "rides_with_core": len(core_window["rides"]),
            "rides_core_not_read": len(core_window["not_read"]),
            "heat_sessions_core": window_summary["heat_sessions_core"],
            "zone3_min": window_summary["zone3_min"],
            "zone4_min": window_summary["zone4_min"],
            "hsi_highest": window_summary["hsi_highest"],
            "core_highest_c": window_summary["core_highest_c"],
            "rides_beyond_core_limits": window_summary["rides_beyond_core_limits"],
            "last_heat_session_date": (
                last_heat_session.strftime("%Y-%m-%d")
                if last_heat_session is not None else None
            ),
            "days_since_last_heat_session": (
                int((report_day - last_heat_session.normalize()).days)
                if last_heat_session is not None else None
            ),
        }

        # Season only: ISO weeks (Monday start), the last 13 up to the
        # report end, from the light list rows.
        if context.get("report_type") == "season":
            last_monday = report_day - pd.Timedelta(days=int(report_day.weekday()))
            week_starts = [last_monday - pd.Timedelta(weeks=k) for k in range(12, -1, -1)]
            first_monday = week_starts[0]

            def _in_weeks(ride_date):
                return bool(
                    ride_date is not None
                    and first_monday <= ride_date < report_end
                )

            def _week_of(ride_date):
                day = ride_date.normalize()
                return day - pd.Timedelta(days=int(day.weekday()))

            weeks = []
            for week_start in week_starts:
                rides = [
                    r for r in core_light["rides"]
                    if _in_weeks(r["date"]) and _week_of(r["date"]) == week_start
                ]
                summary = _core_heat_summary(rides)
                weeks.append({
                    "week_start": week_start.strftime("%Y-%m-%d"),
                    "rides_with_core": len(rides),
                    "heat_sessions_core": summary["heat_sessions_core"],
                    "zone3_min": summary["zone3_min"],
                })

            rides_13w = [r for r in core_light["rides"] if _in_weeks(r["date"])]
            summary_13w = _core_heat_summary(rides_13w)

            heat_exposure_90d = {
                "weeks": weeks,
                "heat_sessions_core_total": summary_13w["heat_sessions_core"],
                "zone3_min_total": summary_13w["zone3_min"],
                "hsi_highest": summary_13w["hsi_highest"],
                "days_since_last_heat_session": core_sensor["days_since_last_heat_session"],
                "rides_core_not_read": sum(
                    1 for r in core_light["not_read"] if _in_weeks(r["date"])
                ),
            }

    # Private (not serialised): read by interpret_training_state.
    context["_heat_recency"] = {
        "report_end": str(report_end),
        "recent_from": str(recent_from),
        "hot_rides": hot_rides,
        "recent_hot_rides": recent_hot_rides,
        "older_hot_rides": older_hot_rides,
        "hot_rides_with_drift": hot_rides_with_drift,
        "recent_hot_rides_with_drift": recent_hot_rides_with_drift,
        "recent_core_heat_sessions": recent_core_heat_sessions,
        "recent_core_beyond_limits": recent_core_beyond_limits,
        "recent_core_rides_with_drift": recent_core_rides_with_drift,
    }

    # --------------------------------------------------
    # MODIFIERS (EXPOSURE-DRIVEN)
    # --------------------------------------------------

    modifiers = {}

    # Heat-driven cardiovascular strain: only when the SAME hot ride also
    # drifted (decoupling > 5%). Temperature alone does not prove the drift
    # (duration and dehydration also cause it), so otherwise leave it unset.
    # CORE rides: the same ride reached Heat Zone 3 or 4 inside the 72 h.
    if recent_hot_rides_with_drift > 0 or recent_core_rides_with_drift > 0:
        modifiers["cardiovascular_drift"] = "heat_induced"

    # Terrain only matters if it alters physiology
    if terrain_max is not None and terrain_max > 20:
        if efficiency_bias is not None and efficiency_bias < -5:
            modifiers["efficiency_bias"] = "terrain_induced"

    # Combined stress signal
    if (
        heat_max is not None and heat_max > 1.0 and
        efficiency_bias is not None and efficiency_bias < -5
    ):
        modifiers["combined_stress"] = "heat_and_terrain"


    # --------------------------------------------------
    # DOMINANT STRESSOR (EXPOSURE FIRST)
    # --------------------------------------------------

    dominant = None

    # CORE rides: a CORE heat session (by CORE's rule) in the 7-day window.
    core_sessions_in_window = (
        (core_sensor or {}).get("heat_sessions_core") or 0
    )

    # "Acute" heat needs a hot ride in the last 72 h and moderate/high heat overall;
    # older or low heat never makes acute_heat the stressor.
    # CORE path: CORE's limits passed in the last 72 h (the heat flag).
    if (
        heat_max is not None and heat_max > 1.0
        and classification in ("moderate", "high")
        and recent_hot_rides > 0
    ) or recent_core_beyond_limits > 0:
        dominant = "acute_heat"

    # Heat is only named when it is actually moderate or high; a low heat
    # score must not make heat the stressor (otherwise null).
    # CORE path: a CORE heat session in the window.
    elif classification in ("moderate", "high") or core_sessions_in_window > 0:
        dominant = "heat"

    # --------------------------------------------------
    # FINAL BLOCK
    # --------------------------------------------------

    def _r(val):
        return round(val, 2) if val is not None else None

    block = {
        # --------------------------------------------------
        # TRUE external load (thermal only)
        # --------------------------------------------------
        "env_load_index_7d": _r(heat_score),
        "heat_load_index_7d": _r(heat_score),

        # --------------------------------------------------
        # THERMAL SOURCE (CRITICAL FOR INTERPRETATION)
        # --------------------------------------------------
        "thermal_source": thermal_source,                 
        "thermal_source_confidence": thermal_confidence,  

        # --------------------------------------------------
        # EXPOSURE (DO NOT AVERAGE AWAY)
        # --------------------------------------------------
        "exposure": {
            "terrain_max": _r(terrain_max),
            "heat_max": _r(heat_max),
            "session_avg_vam_max": _r(vam_max)
        },

        # --------------------------------------------------
        # CONTEXT (NOT LOAD)
        # --------------------------------------------------
        "terrain_context_7d": _r(terrain_mean),
        "vam_mean_7d": _r(vam_mean),

        # --------------------------------------------------
        # INTERPRETATION
        # --------------------------------------------------
        "dominant_stressor": dominant,
        "classification": classification,

        # --------------------------------------------------
        # PHYSIOLOGICAL MODIFIERS
        # --------------------------------------------------
        "modifiers": modifiers,

        # --------------------------------------------------
        # META
        # --------------------------------------------------
        "confidence": thermal_confidence or "contextual",
        "context_window": "7d"
    }

    # CORE keys only when the lists hold a CORE ride: a window without one
    # keeps the block exactly as before.
    if has_core_rides:
        thermal_sources = {
            "core_sensor": int(is_core.sum()),
            "heat_training_load": int((ride_sources == "heat_training_load").sum()),
            "ambient_temp": int((ride_sources == "ambient_temp").sum()),
        }
        ordered = {}
        for key, value in block.items():
            ordered[key] = value
            if key == "thermal_source_confidence":
                ordered["thermal_sources"] = thermal_sources
            elif key == "modifiers":
                ordered["core_sensor"] = core_sensor
                if heat_exposure_90d is not None:
                    ordered["heat_exposure_90d"] = heat_exposure_90d
        block = ordered

    debug(
        context,
        "[T3][HEAT] core totals",
        f"core_rides={len(core_window['rides'])}",
        f"core_not_read={len(core_window['not_read'])}",
        f"light_core_rides={len(core_light['rides'])}",
        f"recent_core_sessions={recent_core_heat_sessions}",
        f"recent_core_beyond_limits={recent_core_beyond_limits}",
        f"recent_core_drift={recent_core_rides_with_drift}",
        f"core_window={core_recent_from} to {report_end}",
        f"core_sensor={core_sensor}"
    )

    debug(
        context,
        "[T3][HEAT] totals",
        f"source={thermal_source}",
        f"rides_scored={int(heat_index.notna().sum()) if heat_index is not None else 0}",
        f"mean_index={_r(heat_load)}",
        f"heat_score={_r(heat_score)}",
        f"heat_max={_r(heat_max)}",
        f"class={classification}",
        f"hot_rides={hot_rides}",
        f"recent_hot={recent_hot_rides}",
        f"hot_with_drift={hot_rides_with_drift}",
        f"recent_hot_with_drift={recent_hot_rides_with_drift}",
        f"recent_window={recent_from} to {report_end}",
        f"dominant={dominant}",
        f"modifiers={modifiers}"
    )

    # attach safely
    pi = context.setdefault("performance_intelligence", {})
    pi["external_load_context"] = block

    return block

# ===========================================================
# CORE sensor rides (per-ride heat record from the connect worker)
# ===========================================================

# Engine name -> the flat key the connect worker sets on an activity row.
HEAT_CORE_FIELDS = {
    "core_max_c": "montis_heat_core_max_c",
    "secs_ge_39_0": "montis_heat_core_secs_ge_39_0",
    "hsi_max": "montis_heat_hsi_max",
    "z3_secs": "montis_heat_z3_secs",
    "z4_secs": "montis_heat_z4_secs",
}


def _is_true(v):
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, str):
        return v.strip().lower() == "true"
    return False


def _heat_minutes(secs):
    """Minutes = round(secs / 60), halves up."""
    return int(np.floor(secs / 60.0 + 0.5))


def _core_heat_rides(df, cfg):
    """
    The CORE rides of one activity list: rows with montis_heat_core_max_c
    ("rides"), and CORE rides whose record was not read yet
    (montis_heat_not_read, "not_read"). Each ride: id, date, the record's
    figures, and CORE's rules applied (cfg = HeatCore).
    """
    out = {"rides": [], "not_read": []}

    if not isinstance(df, pd.DataFrame) or df.empty:
        return out
    if (
        "montis_heat_core_max_c" not in df.columns
        and "montis_heat_not_read" not in df.columns
    ):
        return out

    def col(name):
        if name in df.columns:
            return pd.to_numeric(df[name], errors="coerce")
        return pd.Series(np.nan, index=df.index, dtype=float)

    values = {key: col(name) for key, name in HEAT_CORE_FIELDS.items()}
    decoupling = col("decoupling")

    dates = pd.Series(pd.NaT, index=df.index)
    if "start_date_local" in df.columns:
        try:
            dates = pd.to_datetime(df["start_date_local"], errors="coerce")
            if getattr(dates.dt, "tz", None) is not None:
                dates = dates.dt.tz_localize(None)
        except Exception:
            dates = pd.Series(pd.NaT, index=df.index)

    ids = df["id"] if "id" in df.columns else pd.Series(None, index=df.index)
    not_read = (
        df["montis_heat_not_read"] if "montis_heat_not_read" in df.columns
        else pd.Series(None, index=df.index)
    )

    def val(series, i):
        v = series.iloc[i]
        return None if pd.isna(v) else v

    def num(series, i):
        v = val(series, i)
        return None if v is None else float(v)

    for i in range(len(df)):
        ride_id = val(ids, i)
        ride_id = str(ride_id) if ride_id is not None else None
        ride_date = val(dates, i)
        core_max = num(values["core_max_c"], i)

        if core_max is None:
            if _is_true(not_read.iloc[i]):
                out["not_read"].append({"id": ride_id, "date": ride_date})
            continue

        z3 = num(values["z3_secs"], i)
        z4 = num(values["z4_secs"], i)
        ge39 = num(values["secs_ge_39_0"], i)

        out["rides"].append({
            "id": ride_id,
            "date": ride_date,
            "core_max_c": core_max,
            "hsi_max": num(values["hsi_max"], i),
            "z3_secs": z3,
            "z4_secs": z4,
            "secs_ge_39_0": ge39,
            "decoupling": num(decoupling, i),
            # CORE heat session: 30 min or more in Heat Zone 3.
            "core_session": bool(z3 is not None and z3 >= cfg["core_session_zone3_secs"]),
            # Beyond CORE's limits: any second in Zone 4 or at >= 39.0 °C core.
            "beyond_limits": bool(
                (z4 is not None and z4 > cfg["limit_zone4_secs_above"])
                or (ge39 is not None and ge39 > cfg["limit_core_secs_above"])
            ),
            "reached_zone3": bool(
                (z3 is not None and z3 > 0) or (z4 is not None and z4 > 0)
            ),
        })

    return out


def _core_heat_rides_union(df_light, df_full, cfg):
    """CORE rides of the light list, plus any of the full list it lacks (by id)."""
    light = _core_heat_rides(df_light, cfg)
    full = _core_heat_rides(df_full, cfg)

    rides = list(light["rides"])
    core_ids = {r["id"] for r in rides if r["id"] is not None}
    for r in full["rides"]:
        if r["id"] is not None and r["id"] not in core_ids:
            rides.append(r)
            core_ids.add(r["id"])

    not_read = [r for r in light["not_read"] if r["id"] not in core_ids]
    seen = {r["id"] for r in not_read if r["id"] is not None}
    for r in full["not_read"]:
        if r["id"] is not None and r["id"] not in core_ids and r["id"] not in seen:
            not_read.append(r)
            seen.add(r["id"])

    return {"rides": rides, "not_read": not_read}


def _core_heat_summary(rides):
    """Counted facts over a set of CORE rides; a figure no ride recorded stays null."""
    z3 = [r["z3_secs"] for r in rides if r["z3_secs"] is not None]
    z4 = [r["z4_secs"] for r in rides if r["z4_secs"] is not None]
    hsi = [r["hsi_max"] for r in rides if r["hsi_max"] is not None]
    core = [r["core_max_c"] for r in rides if r["core_max_c"] is not None]

    return {
        "heat_sessions_core": (
            sum(1 for r in rides if r["core_session"]) if (z3 or not rides) else None
        ),
        "zone3_min": _heat_minutes(sum(z3)) if z3 else None,
        "zone4_min": _heat_minutes(sum(z4)) if z4 else None,
        "hsi_highest": round(max(hsi), 2) if hsi else None,
        "core_highest_c": round(max(core), 2) if core else None,
        "rides_beyond_core_limits": sum(1 for r in rides if r["beyond_limits"]),
    }


# ===========================================================
# Utilities
# ===========================================================

def _safe_sum(series):
    if series is None:
        return None
    return float(series.fillna(0).sum())


def _safe_mean(series):
    if series is None or series.dropna().empty:
        return None
    return float(series.mean())


def _safe_max(series):
    if series is None or series.dropna().empty:
        return None
    return float(series.max())


def _safe_count(series, threshold):
    if series is None:
        return None
    return int((series >= threshold).sum())


def _empty_weekly():
    return {
        "anaerobic_repeatability": {},
        "model_diagnostics": {},
        "durability": {},
        "neural_density": {}
    }


def _empty_season():
    return {
        "chronic_state": None,
        "acute_overlay": None
    }
