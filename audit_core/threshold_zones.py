"""
Zones set from the athlete's thresholds (Montis Endurance Profile, 2026-11-14).

The Montis app can move a sport's standard power zones in Intervals.icu onto the athlete's
thresholds ("Use these thresholds for my zones"): the top of Z1 is LT0, the top of Z2 the first
threshold, the top of Z4 the second threshold, each as a whole percent of the FTP of the day the
thresholds were saved. The thresholds themselves are kept in the sport's custom fields:

    HrtLndLt0p   LT0 power, W (empty when LT0 is left to the estimate)
    HrtLndLt1p   first threshold power, W
    HrtLndLt2p   second threshold power, W
    HrtLndLtFtp  FTP on the day the thresholds were saved, W

Intervals.icu then counts each new activity's time in zones at the thresholds, so the engine's
zone distributions need no change. What does change is the personalised Z2: for such an athlete it
is their own Z2 (LT0 to the first threshold), not a share of FTP inferred from the lactate value,
and the second threshold is the tested one, not FTP.

The test "are the zones set from the thresholds" is the app's own (src/lib/thresholdZones.ts):
the zone tops must equal the thresholds' whole percentages. LT0 with no value of its own is the
app's estimate, 85% of first threshold power.
"""

import math

LT0_POWER_SHARE = 0.85


def _positive(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 and math.isfinite(number) else None


def _round_half_up(value):
    """JavaScript's Math.round for positive numbers, which is how the app rounds."""
    return int(math.floor(value + 0.5))


def ride_settings(athlete):
    """The athlete's Ride sport settings from the raw Intervals.icu athlete, or None."""
    sports = (athlete or {}).get("sportSettings") or []
    if isinstance(sports, dict):
        sports = list(sports.values())
    for sport in sports:
        if isinstance(sport, dict) and "Ride" in (sport.get("types") or []):
            return sport
    return None


def z2_from_threshold_zones(athlete, ftp):
    """
    The personalised Z2 of an athlete whose Ride power zones are set from their thresholds, or None
    for anyone else (no thresholds, no standard zone list, or zones that do not sit on them).

    Returns start_w / end_w / start_pct / end_pct like the lactate-inferred Z2, with method
    "thresholds", lt0_estimated, and the second threshold (second_threshold_pct / _w) when the
    athlete has one and Z4 ends at it.
    """
    ride = ride_settings(athlete)
    ftp = _positive(ftp)
    if not ride or not ftp:
        return None
    custom = ride.get("custom_field_values") or {}
    if not isinstance(custom, dict):
        return None
    base = _positive(custom.get("HrtLndLtFtp")) or _positive(ride.get("ftp")) or ftp
    lt1 = _positive(custom.get("HrtLndLt1p"))
    lt2 = _positive(custom.get("HrtLndLt2p"))
    lt0 = _positive(custom.get("HrtLndLt0p"))
    if not lt1:
        return None
    lt0_estimated = lt0 is None
    if lt0 is None:
        lt0 = _round_half_up(lt1 * LT0_POWER_SHARE)
    zones = ride.get("power_zones") or []
    try:
        tops = [float(z) for z in zones]
    except (TypeError, ValueError):
        return None
    if len(tops) < 4:
        return None

    def percent(watts):
        return _round_half_up(watts / base * 100)

    if tops[0] != percent(lt0) or tops[1] != percent(lt1):
        return None
    second = lt2 is not None and tops[3] == percent(lt2)
    result = {
        "start_w": int(round(ftp * tops[0] / 100)),
        "end_w": int(round(ftp * tops[1] / 100)),
        "start_pct": float(tops[0]),
        "end_pct": float(tops[1]),
        "method": "thresholds",
        "lt0_estimated": lt0_estimated,
    }
    if second:
        result["second_threshold_pct"] = float(tops[3])
        result["second_threshold_w"] = int(round(ftp * tops[3] / 100))
    return result
