# audit_core/utils.py

import pandas as pd
from audit_core.errors import AuditHalt
import sys
import datetime
import os
from zoneinfo import ZoneInfo
from datetime import datetime

# ------------------------------------------------------------
# 🌍 Auto-detect Railway environment (staging vs production)
# ------------------------------------------------------------

# Railway provides:
#   RAILWAY_ENVIRONMENT_NAME=staging
#   RAILWAY_ENVIRONMENT_NAME=production

RAILWAY_ENV = os.getenv("RAILWAY_ENVIRONMENT_NAME", "").lower()

# Explicitly suppress debug in production
#IS_DEBUG_ENV = RAILWAY_ENV != "production"
IS_DEBUG_ENV = True # this enabled both prod and staging but stderr is removed. pass ?debug=true


# ------------------------------------------------------------
# Global state
# ------------------------------------------------------------

RUN_TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
GLOBAL_LOGFILE = None
GLOBAL_FILE_HANDLE = None
MAX_STDERR_LINES = 2000
STDERR_COUNT = 0

def set_time_context(context):
    athlete_tz = context.get("timezone") or "UTC"

    try:
        tz = ZoneInfo(athlete_tz)
    except Exception:
        athlete_tz = "UTC"
        tz = ZoneInfo("UTC")

    athlete_now = datetime.now(tz)
    athlete_today = pd.Timestamp(athlete_now).tz_localize(None).normalize()

    context["timezone"] = athlete_tz
    context["athlete_now"] = athlete_now
    context["athlete_today"] = athlete_today

    return context


# ------------------------------------------------------------
# 🙈 Activities Intervals.icu can't share over its API
# ------------------------------------------------------------
# Intervals returns these as stub rows (id, date, source and a
# "<SOURCE> activities are not available via the API" _note) with no metrics.
# They are stripped from every calculation and listed separately.

HIDDEN_ACTIVITY_NOTE = "not available via the API"

SOURCE_NAMES = {
    "STRAVA": "Strava",
    "GARMIN_CONNECT": "Garmin",
    "ZWIFT": "Zwift",
    "WAHOO": "Wahoo",
    "SUUNTO": "Suunto",
    "COROS": "Coros",
    "POLAR": "Polar",
}


def hidden_activity_mask(df):
    """True for the stub rows Intervals.icu can't share over its API, whatever their source."""
    if "_note" not in df.columns:
        return pd.Series(False, index=df.index)
    return df["_note"].fillna("").astype(str).str.contains(HIDDEN_ACTIVITY_NOTE, case=False, regex=False)


def hidden_activity_records(df):
    """Id, start time and source of each stub row, one per activity id."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []

    records = {}
    for row in df[hidden_activity_mask(df)].to_dict(orient="records"):
        activity_id = row.get("id")
        if activity_id is None or pd.isna(activity_id):
            continue
        start = row.get("start_date_local")
        record = records.setdefault(str(activity_id), {
            "id": str(activity_id),
            "start_date_local": "" if start is None or pd.isna(start) else str(start).replace(" ", "T"),
            "source": "",
        })
        if not record["source"] and row.get("source"):
            record["source"] = str(row["source"])
    return list(records.values())


def hidden_activities_in_period(context, start, end):
    """Stub activities dated start..end (inclusive)."""
    if not (start and end):
        return []
    first, last = str(start)[:10], str(end)[:10]
    return [
        a for a in context.get("hidden_activities") or []
        if a["start_date_local"][:10] and first <= a["start_date_local"][:10] <= last
    ]


def hidden_source_name(source):
    """Display name for an activity source, e.g. STRAVA → Strava; "" when unknown."""
    source = str(source or "").upper()
    return SOURCE_NAMES.get(source) or source.replace("_", " ").title()


def hidden_activities_sentence(hidden, when):
    """Why Montis can't see these activities, for halt messages; "" when there are none."""
    if not hidden:
        return ""
    names = sorted({hidden_source_name(a["source"]) for a in hidden if a["source"]})
    one = len(hidden) == 1
    what = "1 activity" if one else f"{len(hidden)} activities"
    origin = f" from {' and '.join(names)}" if names else ""
    it = "it" if one else "them"
    return (
        f"{what}{origin} {when} can't be shared by Intervals.icu with other apps, "
        f"so Montis can't see {it}. Connect your watch or bike computer directly to "
        f"Intervals.icu (Settings → Connections), or upload the FIT files, to include {it}."
    )


# ------------------------------------------------------------
# 🙈 Load of the hidden activities, from Intervals.icu's day load
# ------------------------------------------------------------
# Each Intervals.icu wellness day carries ctlLoad and atlLoad: the training
# load Intervals.icu itself counted that day, hidden activities included.
# On a day with at least one stub row, the hidden load of the day is
# max(ctlLoad, atlLoad) minus the visible activities' icu_training_load,
# counted only when above 0. It is a figure of the day, never of one activity.
# No wellness row or no load field for the day: nothing.

HIDDEN_LOAD_NOTE = (
    "Training load figures include the load of activities Intervals.icu can't share "
    "with Montis: for each such day, the load Intervals.icu counted that day minus the "
    "load of the activities Montis can see. Their time, distance and intensity are unknown."
)


def _day_key(value):
    ts = pd.to_datetime(value, errors="coerce")
    return None if pd.isna(ts) else ts.strftime("%Y-%m-%d")


def compute_hidden_day_loads(wellness, visible, hidden):
    """{"YYYY-MM-DD": load} for each day with a hidden activity (rule above)."""
    days = {a["start_date_local"][:10] for a in hidden or [] if a.get("start_date_local")}
    if not days:
        return {}

    well = wellness if isinstance(wellness, pd.DataFrame) else pd.DataFrame(list(wellness or []))
    day_col = "id" if "id" in well.columns else "date" if "date" in well.columns else None
    if well.empty or day_col is None or not ({"ctlLoad", "atlLoad"} & set(well.columns)):
        return {}

    counted = {}
    for row in well.to_dict(orient="records"):
        day = _day_key(row.get(day_col))
        if day not in days:
            continue
        values = [
            float(v) for v in (row.get("ctlLoad"), row.get("atlLoad"))
            if v is not None and not pd.isna(pd.to_numeric(v, errors="coerce"))
        ]
        if values:
            counted[day] = max(values)
    if not counted:
        return {}

    acts = visible if isinstance(visible, pd.DataFrame) else pd.DataFrame(list(visible or []))
    seen = {}
    if not acts.empty and "start_date_local" in acts.columns:
        for row in acts.to_dict(orient="records"):
            day = _day_key(row.get("start_date_local"))
            if day not in counted:
                continue
            key = str(row.get("id")) if row.get("id") is not None else id(row)
            load = pd.to_numeric(row.get("icu_training_load"), errors="coerce")
            seen[key] = (day, 0.0 if pd.isna(load) else float(load))

    loads = {}
    for day, total in counted.items():
        visible_load = sum(load for d, load in seen.values() if d == day)
        hidden_load = int(round(total - visible_load))
        if hidden_load > 0:
            loads[day] = hidden_load
    return loads


# Season report wellness window. Mirrors the worker's DATA_WINDOWS.WELLNESS_DAYS (42).
# The worker sends the season report wellness for its whole activity range, so the
# day load of older hidden activities can be read; every other season figure keeps
# using the last 42 days before the newest wellness day, both ends included, as
# before (Clive, 2026-11-23).
SEASON_WELLNESS_DAYS = 42


def trim_wellness_rows(rows, days):
    """Wellness rows dated from (newest row's day - days) to the newest, inclusive."""
    keyed = [(_day_key(r.get("id") or r.get("date")) if isinstance(r, dict) else None, r) for r in rows]
    known = [d for d, _ in keyed if d]
    if not known:
        return rows
    first = (pd.Timestamp(max(known)) - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    return [r for d, r in keyed if d is None or d >= first]


def hidden_load_days(context, start=None, end=None, full_list=False):
    """{Timestamp(day): load} of context["hidden_day_loads"], start..end inclusive.
    full_list: only days with a stub in the full (7-day detailed) activity list."""
    loads = context.get("hidden_day_loads") or {}
    if not loads:
        return {}
    if full_list:
        full_days = {
            a["start_date_local"][:10] for a in context.get("hidden_activities") or []
            if a.get("in_full_list") and a.get("start_date_local")
        }
        loads = {d: v for d, v in loads.items() if d in full_days}
    first = _day_key(start) if start is not None else None
    last = _day_key(end) if end is not None else None
    return {
        pd.Timestamp(d): v for d, v in sorted(loads.items())
        if (first is None or d >= first) and (last is None or d <= last)
    }



# ------------------------------------------------------------
# 🔎 Debug Logger (Auto-suppressed in Production)
# ------------------------------------------------------------

def debug(*args):

    global GLOBAL_LOGFILE, GLOBAL_FILE_HANDLE, STDERR_COUNT

    if not IS_DEBUG_ENV:
        return

    try:
        if not args:
            return

        if isinstance(args[0], dict):
            context = args[0]
            msgs = args[1:]
        else:
            context = {}
            msgs = args

        report_type = os.getenv("REPORT_TYPE", "unknown").lower()

        if GLOBAL_LOGFILE is None:
            reports_dir = os.path.join(os.getcwd(), "reports")
            os.makedirs(reports_dir, exist_ok=True)
            GLOBAL_LOGFILE = os.path.join(
                reports_dir,
                f"report_{report_type}_local_prod_debug.log"
            )

        ts = datetime.now().strftime("%H:%M:%S")
        msg = " ".join(str(m) for m in msgs)
        msg_out = f"[{ts}] {msg}"

       
        context.setdefault("debug_trace", []).append(msg_out)

        # stdout/stderr → local terminal only (not Railway)
        if not os.getenv("RAILWAY_ENVIRONMENT_NAME"):
            print(msg_out)

            if STDERR_COUNT < MAX_STDERR_LINES:
                sys.stderr.write(msg_out + "\n")
                sys.stderr.flush()
                STDERR_COUNT += 1

        # persistent debug file
        if GLOBAL_FILE_HANDLE is None:
            GLOBAL_FILE_HANDLE = open(GLOBAL_LOGFILE, "w", encoding="utf-8")

        GLOBAL_FILE_HANDLE.write(msg_out + "\n")
        GLOBAL_FILE_HANDLE.flush()

    except Exception as e:
        sys.stderr.write(f"[debug-failure] {e}\n")
        sys.stderr.flush()


def validate_dataset_integrity(df: pd.DataFrame) -> bool:
    """Basic dataset sanity check — ensures no NaNs in critical fields."""
    required = ["moving_time", "icu_training_load"]
    if not all(col in df.columns for col in required):
        raise ValueError(f"Missing required columns in dataset: {required}")
    if df[required].isnull().values.any():
        raise ValueError("Null values detected in dataset integrity check.")
    return True


def validate_wellness_alignment(activity_df: pd.DataFrame, wellness_df: pd.DataFrame, context=None) -> bool:
    """Ensure wellness data covers the same date window as activity dataset."""

    # --- Defensive guards ---
    if activity_df is None or activity_df.empty:
        debug(context or {}, "⚠ No activity data provided — skipping wellness alignment.")
        return True
    if wellness_df is None or (isinstance(wellness_df, pd.DataFrame) and wellness_df.empty):
        debug(context or {}, "⚠ No wellness data provided — skipping wellness alignment.")
        return True

    df = activity_df.copy()
    if "start_date_local" not in df.columns:
        raise AuditHalt("❌ validate_wellness_alignment: start_date_local missing from activity_df")

        # --- Determine activity window ---
    start = pd.to_datetime(df["start_date_local"]).min()
    end = pd.to_datetime(df["start_date_local"]).max()
    debug(context or {}, f"[T1] Wellness alignment window (tz-aware): {start} → {end}")

    # Convert to naive (date only) for fair comparison
    start_date = start.tz_convert(None).date() if start.tzinfo else start.date()
    end_date = end.tz_convert(None).date() if end.tzinfo else end.date()

    # --- Normalize wellness dates ---
    if isinstance(wellness_df, list):
        wellness_df = pd.DataFrame(wellness_df)

    if "date" not in wellness_df.columns:
        if "id" in wellness_df.columns:
            wellness_df["date"] = pd.to_datetime(wellness_df["id"]).dt.date
        else:
            debug(context or {},"⚠ Wellness data missing date/id column — cannot align.")
            return False

    w_dates = pd.to_datetime(wellness_df["date"], errors="coerce").dropna().sort_values()
    if w_dates.empty:
        debug(context or {}, "⚠ Wellness dataset contains no valid dates.")
        return False

    # Convert wellness timestamps to naive dates
    w_start_date = w_dates.min().date()
    w_end_date = w_dates.max().date()
    debug(context or {}, f"[T1] Wellness date range: {w_start_date} → {w_end_date}")

    # --- Compare as naive date objects ---
    if w_start_date > end_date or w_end_date < start_date:
        debug(context or {}, f"⚠ Wellness window misaligned ({w_start_date}–{w_end_date} vs {start_date}–{end_date})")
        return False

    debug(context or {}, "✅ Wellness alignment check passed.")
    return True

# PREFETCH RESOLUTION
def resolve_prefetched(name, context, fetch_fn=None, **kwargs):
    """
    Generic resolver for any prefetched dataset.
    Mirrors T0 resolve_dataset() pattern but works for any name.
    """
    pre = context.get("prefetched", {})

    # ✅ 1. Use prefetched data if available
    if name in pre and pre[name]:
        debug(context, f"[PREFETCH] Using prefetched '{name}' ({len(pre[name])} records)")
        return pre[name]

    # ✅ 2. Never fetch in prefetched (Railway) mode
    #    (report.py --direct has nothing prefetched and reads Intervals.icu itself)
    if "prefetched" in context and not context.get("direct_intervals"):
        debug(context, f"[PREFETCH] Skipping external fetch for '{name}' (prefetched mode)")
        return []

    # ✅ 3. Fallback to fetch_fn only in local/dev
    if fetch_fn:
        debug(context, f"[PREFETCH] Fetching '{name}' via {fetch_fn.__name__}()")
        return fetch_fn(context, **kwargs)

    # 🚫 Safe default
    debug(context, f"[PREFETCH] No prefetched data or fetch function for '{name}'")
    return []

