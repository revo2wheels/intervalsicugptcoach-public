# audit_core/tier2_extended_metrics.py

from audit_core.utils import debug
from coaching_cheat_sheet import CHEAT_SHEET
from audit_core.threshold_zones import z2_from_threshold_zones
import numpy as np

def compute_extended_metrics(context):
    """
    Tier-2 Extended Metrics for URF v5.1
    ------------------------------------
    CONSUMES authoritative CTL / ATL / TSB from context["load_metrics"]
    DOES NOT calculate training load.
    """

    # ---------------------------------------------------------
    # 0️⃣ REQUIRE authoritative load_metrics
    # ---------------------------------------------------------
    lm = context.get("load_metrics", {})

    if not all(k in lm for k in ("CTL", "ATL", "TSB")):
        debug(context, "[EXT-FATAL] load_metrics missing CTL/ATL/TSB — upstream injection failed")
        context.setdefault("extended_metrics", {})
        context.setdefault("adaptation_metrics", {})
        context.setdefault("trend_metrics", {})
        context.setdefault("correlation_metrics", {})
        return context

    debug(
        context,
        f"[EXT-LOAD] Using injected load_metrics "
        f"CTL={lm['CTL'].get('value')} "
        f"ATL={lm['ATL'].get('value')} "
        f"TSB={lm['TSB'].get('value')}"
    )

    # ---------------------------------------------------------
    # 🧠 Personalized Endurance (Z2) Calibration via Lactate Context
    # ---------------------------------------------------------
    try:
        lac_summary = context.get("lactate_summary", {})
        ftp = (
            context.get("athleteProfile", {}).get("ftp")
            or context.get("ftp")
        )

        if lac_summary and ftp:
            mean_lac = lac_summary.get("mean")
            latest_lac = lac_summary.get("latest")
            samples = lac_summary.get("samples", 0)

            if samples > 0 and isinstance(mean_lac, (int, float)):
                # --- Step 1: Heuristic inference for LT1 (aerobic threshold)
                if mean_lac < 2.0:
                    z2_start_pct = 0.70
                elif mean_lac < 3.0:
                    z2_start_pct = 0.65
                else:
                    z2_start_pct = 0.60

                z2_end_pct = 0.75  # typical endurance upper limit

                z2_start_w = round(ftp * z2_start_pct)
                z2_end_w = round(ftp * z2_end_pct)

                # --- Step 2: Save to context
                context["personalized_z2"] = {
                    "start_w": z2_start_w,
                    "end_w": z2_end_w,
                    "start_pct": round(z2_start_pct * 100, 1),
                    "end_pct": round(z2_end_pct * 100, 1),
                    "method": "lactate_inferred",
                    "mean_lactate": mean_lac,
                    "latest_lactate": latest_lac,
                    "samples": samples,
                }

                debug(
                    context,
                    f"[Z2] Personalized endurance zone inferred from lactate "
                    f"→ {z2_start_w}-{z2_end_w}W "
                    f"({z2_start_pct*100:.1f}-{z2_end_pct*100:.1f}%), "
                    f"mean_lac={mean_lac}, latest={latest_lac}, samples={samples}"
                )
            else:
                debug(context, f"[Z2] No valid numeric lactate samples (samples={samples}, mean={mean_lac}) → skipping personalized Z2.")

        else:
            debug(context, "[Z2] No lactate context or FTP missing — using default FTP-based Z2.")

    except Exception as e:
        debug(context, f"[Z2] ⚠️ Personalized Z2 inference failed → {e}")

    # ---------------------------------------------------------
    # 🎯 Zones set from the athlete's thresholds (Montis Endurance Profile, 2026-11-14)
    # When the Ride power zones sit on the thresholds kept in the sport's fields, the athlete's own
    # Z2 (LT0 to the first threshold) is the personalised Z2, in place of the share of FTP inferred
    # from the lactate value above, and the second threshold is the tested one, not FTP.
    # Any other athlete keeps the block above exactly as it was (audit_core/threshold_zones.py).
    # ---------------------------------------------------------
    try:
        z2_ftp = context.get("athleteProfile", {}).get("ftp") or context.get("ftp")
        z2_athlete = context.get("athlete_raw") or context.get("athlete") or {}
        z2_thresholds = z2_from_threshold_zones(z2_athlete, z2_ftp)
        if z2_thresholds:
            lac = context.get("lactate_summary", {}) or {}
            if lac.get("samples"):
                z2_thresholds["mean_lactate"] = lac.get("mean")
                z2_thresholds["latest_lactate"] = lac.get("latest")
                z2_thresholds["samples"] = lac.get("samples")
            context["personalized_z2"] = z2_thresholds
            second_w = z2_thresholds.get("second_threshold_w") or z2_ftp
            context["power_lactate"] = {
                "method": "thresholds",
                "lt1_w": z2_thresholds["end_w"],                      # first threshold = top of Z2
                "lt2_w": second_w,                                     # second threshold = top of Z4, FTP when the athlete has none
                "lt2_source": "tested" if z2_thresholds.get("second_threshold_w") else "ftp",
                "zones": {
                    "z1": [0, z2_thresholds["start_w"]],              # recovery, below LT0
                    "z2": [z2_thresholds["start_w"], z2_thresholds["end_w"]],
                    "z3": [z2_thresholds["end_w"], second_w],
                },
                "source": "threshold_zones",
            }
            debug(
                context,
                f"[Z2] Zones set from thresholds → personalised Z2 "
                f"{z2_thresholds['start_w']}-{z2_thresholds['end_w']}W "
                f"({z2_thresholds['start_pct']:.0f}-{z2_thresholds['end_pct']:.0f}%), "
                f"second threshold {second_w}W, LT0 estimated={z2_thresholds['lt0_estimated']}"
            )
    except Exception as e:
        debug(context, f"[Z2] ⚠️ Threshold zones check failed → {e}")

    # ---------------------------------------------------------
    # 🧪 Lactate-inferred Power Zones (LT1 / LT2 anchors)
    # ONLY if personalized_z2 exists
    # ---------------------------------------------------------
    if "personalized_z2" in context and context["personalized_z2"].get("method") != "thresholds":
        corr = context.get("lactate_summary", {}).get("corr_with_power")
        corr_threshold = CHEAT_SHEET["thresholds"]["Lactate"].get("corr_threshold", 0.6)

        if isinstance(corr, (int, float)) and corr >= corr_threshold:
            z2 = context["personalized_z2"]

            context["power_lactate"] = {
                "method": "lactate_inferred",
                "lt1_w": z2["start_w"],     # LT1 anchor
                "lt2_w": ftp,              # LT2 assumed FTP
                "zones": {
                    "z1": [0, z2["start_w"]],
                    "z2": [z2["start_w"], z2["end_w"]],
                    "z3": [z2["end_w"], ftp],
                },
                "confidence_r": round(corr, 3),
                "source": "extended_metrics",
            }

            debug(
                context,
                f"[EXT] Lactate power zones emitted → "
                f"LT1={z2['start_w']}W LT2={ftp}W (r={corr:.2f})"
            )

    # ---------------------------------------------------------
    # 🧩 Lactate–Power Calibration Confidence and Zone Source (Cheat Sheet–driven)
    # ---------------------------------------------------------
    try:
        # --- Step 1: Pull correlation + sample info from context
        corr = context.get("lactate_summary", {}).get("corr_with_power")
        samples = context.get("lactate_summary", {}).get("samples", 0)

        # --- Step 2: Pull defaults from CHEAT_SHEET
        lac_defaults = CHEAT_SHEET["thresholds"].get("Lactate", {})
        lt1_default = lac_defaults.get("lt1_mmol", 2.0)
        lt2_default = lac_defaults.get("lt2_mmol", 4.0)
        corr_threshold = lac_defaults.get("corr_threshold", 0.6)

        # --- Step 3: Advice references
        lactate_advice = CHEAT_SHEET["advice"].get("Lactate", {})
        strong_msg = lactate_advice.get("correlation_strong", "Lactate-power correlation strong.")
        weak_msg = lactate_advice.get("correlation_weak", "Lactate-power correlation weak.")
        no_data_msg = lactate_advice.get("no_data", "No lactate data detected — FTP defaults used.")

        valid_corr = isinstance(corr, (int, float)) and corr >= corr_threshold

        # --- Step 4: Apply logic
        if samples > 0 and valid_corr:
            context["lactate_thresholds"] = {
                "lt1": lt1_default,
                "lt2": lt2_default,
                "source": "cheat_sheet"
            }
            context["zones_calibration_source"] = "lactate_test"
            context["zones_calibration_reason"] = (
                f"{strong_msg} Using LT1={lt1_default} mmol/L, LT2={lt2_default} mmol/L "
                f"(r={corr:.2f}, corr≥{corr_threshold})."
            )

            debug(
                context,
                f"[ZONES] ✅ Lactate-based calibration active → "
                f"LT1={lt1_default} LT2={lt2_default} (corr={corr:.2f}≥{corr_threshold})"
            )

        elif samples > 0 and not valid_corr:
            context["zones_calibration_source"] = "FTP defaulted"
            context["zones_calibration_reason"] = (
                f"{weak_msg} (r={corr}, corr<{corr_threshold}) → FTP-based zones used."
            )
            debug(context, f"[ZONES] ⚠️ Lactate correlation too low (r={corr}) → fallback to FTP")

        else:
            context["zones_calibration_source"] = "FTP defaulted"
            context["zones_calibration_reason"] = no_data_msg
            debug(context, "[ZONES] 💤 No lactate data available → FTP defaulted")

    except Exception as e:
        context["zones_calibration_source"] = "FTP defaulted"
        context["zones_calibration_reason"] = f"Error during lactate calibration → {e}"
        debug(context, f"[ZONES] ⚠️ Lactate calibration failed → {e}")

    debug(context, "[EXT] Extended metrics assembled (ICU authoritative load)")
    return context

