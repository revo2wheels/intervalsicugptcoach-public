# Montis Coaching Intelligence Design

Montis uses a deterministic coaching pipeline that separates measurement, interpretation, operational decision-making, strategic governance, and report rendering.

This document describes the **current production design** and matches the updated Coaching Intelligence Pipeline used on the Montis architecture webpage.

### Current Versions
* **Performance Intelligence:** `PI_v1.61`
* **Energy System Progression Engine:** `espe_v1.2`
* **Adaptive Decision Engine:** `ade_v2.21`
* **Semantic contract:** URF v5.1

## Coaching Intelligence Pipeline

```text
VALIDATED TIER-1 / TIER-2 OUTPUTS
                │
                ▼
Performance Intelligence — PI v1.61
WDRM / ISDM / NDLI
                │
                ▼
Training State
load_accepting / recovery_priority
                │
                ▼
Energy System Progression — ESPE v1.2
Power-curve adaptation state
                │
                ▼
ADE v2.21 BASE DECISION — CAN
Operational capacity and risk
                │
                ▼
PHASE + EVENT GOVERNANCE — SHOULD
Recovery, build, taper and event-form control
                │
                ▼
SEMANTIC OUTPUT
Actions / Guidance / Alignment / Event Context
                │
                ▼
LLM RENDERING
Read-only interpretation
```

The Coaching Intelligence Pipeline operates only on validated outputs from the technical pipeline.

It does not recompute canonical metrics and does not allow the LLM to invent or modify coaching logic.

## Stage 1 — Performance Intelligence

Performance Intelligence evaluates how the athlete expresses fitness under current stress.

It uses three model contracts:

### WDRM — Anaerobic Repeatability

WDRM summarises the depth and frequency of supra-threshold W′ engagement.

#### Core Inputs
* `icu_w_prime`
* `icu_rolling_w_prime`
* `icu_max_wbal_depletion`
* `icu_joules_above_ftp`

#### Current Outputs
* Maximum W′ depletion percentage.
* Mean W′ depletion percentage.
* Moderate-depletion session count.
* High-depletion session count.
* Total joules above FTP.
* W′ utilisation divergence.

WDRM measures anaerobic exposure and repeated deep depletion.

It does not currently calculate:

* W′ recovery rate between efforts.
* Percentage recovery before the next effort.
* Depletion velocity.
* Repeatability decay curves.

### ISDM — Durability

ISDM evaluates cardiovascular and output stability using activity-level decoupling.

#### Core Inputs
* `decoupling`
* `moving_time`

#### Current Outputs
* Mean absolute decoupling.
* Maximum decoupling.
* High-drift session count.
* Long-session count.
* Durability state.

#### Durability States
* `drifting`
* `improving`
* `stable_improving`
* `stable`

ISDM is currently an activity-level durability model.

It does not yet compare first-half versus second-half power or calculate late-session power decay from stream data.

### NDLI — Neural Density

NDLI summarises high-intensity exposure and density proxies.

#### Core Inputs
* `icu_joules_above_ftp`
* `icu_intensity`
* `icu_efficiency_factor`
* `icu_variability_index`

#### Current Outputs
* Rolling joules above FTP.
* High-intensity day or session count.
* Mean intensity factor.
* Mean efficiency factor.
* Mean variability index.

NDLI does not directly measure central nervous system fatigue.

It uses deterministic intensity-density proxies to identify concentrated high-intensity demand.

### Performance Intelligence Scope

| Report | Data scope |
|---|---|
| Weekly | 7-day FULL dataset |
| Season | 90-day LIGHT chronic analysis plus 7-day FULL acute overlay |
| Summary | Chronic analysis plus acute overlay |

Weekly analysis retains the highest available data fidelity and is not reduced to match the season dataset.

## Stage 2 — Training State

Montis combines load, wellness, forecast, and Performance Intelligence into a consolidated Training State.

### Inputs
* CTL.
* ATL.
* TSB.
* HRV ratio.
* Future fatigue classification.
* Recovery index.
* WDRM exposure.
* Durability state.
* NDLI intensity exposure.
* Environmental context where available.

### Primary TSB Governance

| TSB | Primary state |
|---:|---|
| `≤ -30` | `maladaptation_risk` |
| `≤ -20` | `functional_overreach` |
| `≤ -10` | `load_pressure` |
| `≥ 10` | `fresh` |

The final athlete-facing state may also be expressed as:

* Recovery Deficit.
* High Load.
* Load Pressure.
* Adaptation Pressure.
* Productive Load.
* Stable.

For ADE, these are compressed into two operational states:

```text
load_accepting
recovery_priority
```

These states answer:

> Can the athlete tolerate additional training stress?

## Stage 3 — Energy System Progression

ESPE evaluates power-curve progression using two normalized comparison windows.

It is stateless and deterministic.

### Normal Input Contract

```text
power_curve
 └─ Sport
     ├─ current
     ├─ previous
     ├─ window_days
     ├─ models
     └─ curve_regression
```

The normal production configuration uses two equal rolling windows, typically approximately 84 days.

ESPE itself does not decide whether the report is weekly or seasonal. It evaluates the comparison pair supplied upstream.

### Supported Sports
* Ride.
* Run when valid running power exists.

### Anchor Durations
* 5 seconds.
* 1 minute.
* 5 minutes.
* 20 minutes.
* 60 minutes.

### Primary Energy-System Mapping

| Anchor | Primary system |
|---|---|
| 1 minute | Anaerobic |
| 5 minutes | VO₂ |
| 20 minutes | Threshold |
| 60 minutes | Aerobic durability |

The 5-second anchor is available for context but is not one of the four primary `system_status` domains.

### Comparison Method

```text
delta_percent = (current - previous) / previous
```

### Current ESPE Outputs

```text
energy_system_progression
 └─ sports
     └─ Sport
         ├─ supported
         ├─ curve_window
         ├─ power_curve_anchors
         ├─ delta_percent
         ├─ curve_dynamics
         ├─ system_status
         ├─ system_status_timeline
         ├─ derived_metrics
         ├─ curve_regression
         ├─ curve_quality
         ├─ power_model
         ├─ plateau_detected
         ├─ adaptation_bias
         ├─ adaptation_state
         ├─ curve_profile
         ├─ curve_profile_basis       (Ride only: positions | slope)
         ├─ rank_group                (Ride only: Male | Female)
         ├─ rank_positions            (Ride only: 5s … 4h)
         ├─ rank_strongest            (Ride only: duration, position)
         ├─ rank_weakest              (Ride only: duration, position)
         ├─ fade_pct_per_doubling     (Ride only)
         ├─ short_power_share_pct     (Ride only: 5s, 1m, 5m)
         ├─ curve_profile_basis       (Run: steps | slope)
         ├─ pace_steps                (Run only)
         ├─ vdot_by_distance          (Run only: 5k, 10k, half, marathon)
         ├─ vdot_drop_pct             (Run only)
         └─ system_guidance
```

Ride Profile name and positions (2026-12-09):

* `rank_positions`: Intervals.icu's rank of the current Ride curve (the one `curve_regression` comes from), asked with `includeRanks=true` on the existing power-curve call. Ordered map of `5s, 15s, 30s, 60s, 2m, 3m, 5m, 10m, 20m, 60m, 2h, 3h, 4h` → the share of the group the athlete is ahead of, by W/kg (0–100, one decimal; higher is stronger). A duration with no figure is left out.
* `rank_group`: `Male` or `Female` from the athlete's sex in Intervals.icu (all men or all women, not the age group). Sex unknown, or no ranks for the group → `rank_group`, `rank_positions`, `rank_strongest` and `rank_weakest` are all null.
* `rank_strongest` / `rank_weakest`: `{duration, position}`, the highest and lowest position; on a tie the shorter duration.
* `curve_profile`, when positions exist (`curve_profile_basis: "positions"`): from the strongest duration — 5s or 15s `sprinter`; 30s or 60s `anaerobic_specialist`; 2m or 3m `punchy`; 5m or 10m `punchy_climber`; 20m or 60m `time_trialist`; 2h, 3h or 4h `endurance_specialist`; `all_rounder` when strongest minus weakest is under 10 points. The table and the 10 are the builder's proposal, kept in `coaching_cheat_sheet.py` (`rank_profile_by_strongest`, `rank_profile_all_rounder_spread`); no published source gives them. Without positions (`curve_profile_basis: "slope"`) the slope bands apply unchanged. Run gets none of these keys (Run's own reads are below).
* Where the ranks come from: `--direct` and the engine's own fetch (`fetch_power_curves`) add `includeRanks=true` to the Ride call; the Worker's prefetched dataset (default local mode and Railway, normalised in `app.py`) carries them only once the connect worker's report prefetch asks for them (`reports_.js`, `includeRanks` on the Ride `powerCurvesExt` calls).

The fade and short-power fields are the reads of the athlete's own curve; they do not set the name.

* `fade_pct_per_doubling`: from Intervals.icu's line through the current curve from 10 min to under 4 h (`mapPlot.poSlope`, `mapPlot.poIntercept`, W/kg against ln seconds): `-slope × ln 2 ÷ (slope × ln 600 + intercept) × 100`, one decimal. The drop per doubling of time as a share of the line's own value at 10 min. Null when slope or intercept is missing or the line at 600 s is not positive.
* `short_power_share_pct`: the current curve's 5 s, 1 min and 5 min anchors (`power_curve_anchors.values`) as a whole-number percent of `power_model.cp`. A key is null when its anchor or CP is missing.

Run "Why this profile" (2026-12-09):

* Data: Intervals.icu `GET /athlete/{id}/activity-pace-curves` for ESPE's current window (`oldest`/`newest` = the dates of the current curve id `r.<start>.<end>`), `type=Run` (the Run sport as the athlete's sport settings define it; every type in it counts, nothing is filtered by Montis), `distances=400,800,1500,5000,10000,21097.5,42195`. The answer is one row per activity: the activity id and its best time (s) at each asked distance (a shorter list when the run was shorter). A second call with `gap=true` gives the same rows as grade-adjusted pace; it is made only when the first held an activity. Kept in the Run block as `current_pace` and `current_pace_gap`. `--direct` calls it in `fetch_power_curves`; the Worker's report prefetch calls it in `reports_.js` (`run_pace_curves: {plain, gap}`) and `app.py` normalises it. Both are made whether or not the Run power curve came back.
* Best time at a distance: the lowest plain time among the activities (on a tie the first in Intervals.icu's answer). Exact distances only. Grade-adjusted pace never sets a time, a band, a VDOT or the name.
* `pace_steps`: up to three items in this order, each only when both distances have a best time: 400→800 m, 800→1500 m, 5000→10000 m. `{from, to, from_secs, to_secs, pace_loss_pct, band, band_group, gap_faster_pct}`. KsA = pace(from) ÷ pace(to) (s/m); `pace_loss_pct` = (pace(to) ÷ pace(from) − 1) × 100, one decimal. `band` from KsA against the percentiles for the athlete's sex in Intervals.icu (`run_ksa_percentiles` in `coaching_cheat_sheet.py`): `very_high` ≥ P90, `high` P75 to < P90, `upper_middle` median to < P75, `lower_middle` P25 to < median, `low` < P25. `band_group` `Male` or `Female`. Sex unknown → `band` and `band_group` null; the percent is still given.
* `gap_faster_pct` on a step: ((plain from + plain to) ÷ (GAP from + GAP to) − 1) × 100, one decimal, where each GAP time is the GAP time of the same activity that set that plain best. Null when either GAP time is missing (for example a run with no elevation). No cut-off and no flag.
* `vdot_by_distance`: for 5000 m (`5k`), 10000 m (`10k`), 21097.5 m (`half`), 42195 m (`marathon`) where a best time exists: `{secs, vdot, gap_faster_pct}`. VDOT = VO2 ÷ fraction with VO2 = −4.60 + 0.182258 v + 0.000104 v² (v in m/min) and fraction = 0.8 + 0.1894393 e^(−0.012778 t) + 0.2989558 e^(−0.1932605 t) (t in min), one decimal (5 km in 25:00 = 38.3). `gap_faster_pct` here = (plain ÷ GAP of the same activity − 1) × 100.
* `vdot_drop_pct`: percent fall from the 5 km VDOT to the VDOT of the longest distance present (unrounded VDOTs), one decimal; negative when it rises. Null unless 5 km and a longer one exist.
* `curve_profile` for Run, `curve_profile_basis: "steps"`: when at least one short step (400→800 or 800→1500) and the 5000→10000 step both have a band — `speed_runner` when every banded short step is `high` or `very_high` and 5→10 km is `lower_middle` or `low`; `endurance_runner` when every banded short step is `lower_middle` or `low` and 5→10 km is `high` or `very_high`; otherwise `balanced_runner`. This rule is Montis's own (agreed 9 Dec 2026); no published source gives one. Otherwise the slope bands name it as before (`curve_profile_basis: "slope"`, names `endurance_runner`, `balanced_runner`, `punchy_runner`, `speed_runner`), or null basis when there is no slope.
* No Run power curve: the Run block stays `{"supported": false, "reason": "missing current power data"}` and, when there are pace reads, adds only `curve_profile` (from the steps, else `unknown`), `curve_profile_basis` (`steps` or null), `pace_steps`, `vdot_by_distance` and `vdot_drop_pct`. No state, anchors, model or plateau is made up. The adaptive decision engine and the ESPE coaching action skip it, as before (they read supported blocks only).
* Sources: men's percentiles Blödorn W, Döring F. Sci Rep 2025;15:20184 (doi:10.1038/s41598-025-06009-6); women's Blödorn W, Döring F. BMC Res Notes 2025;18:196 (doi:10.1186/s13104-025-07256-6); both German national top-30 lists on the track, 1980–2022 (no road, recreational or masters norms, nothing beyond 10,000 m). VDOT: Daniels J, Gilbert J. Oxygen Power, 1979 (printed pages 97 and 99).

ESPE already consumes and exposes:

* CP.
* W′.
* pMax.
* FTP.
* Regression slope.
* Regression R².
* Curve quality.
* Curve profile.
* Plateau state.
* Adaptation bias.
* Adaptation state.

When no previous comparison window exists, ESPE returns a baseline state rather than manufacturing progression.

This stage answers:

> Is current training producing measurable adaptation?

## Stage 4 — ADE Base Decision

ADE v2.21 determines what the athlete can handle now.

### ADE Inputs
* Operational state.
* Risk flag.
* Forecast fatigue class.
* Planned load trend.
* HRV ratio.
* ESPE adaptation state.
* Nutrition context when confidence is adequate.
* Target-event priority and proximity.
* Event-form status.
* Taper state.

ADE produces a **pre-phase-governance** score and directive.

### ADE Base Principle

```text
ADE = CAN
```

The ADE base decision represents immediate operational capacity.

## Stage 5 — Phase and Event Governance

Phase and event governance determine what the athlete should do.

### Governance Inputs
* Current phase.
* Projected phase.
* Recent fatigue streak.
* Recovery or deload requirement.
* Planned load direction.
* Taper requirement.
* Event TSB against target range.
* Controlled sharpening when projected form is too fresh.

### Phase Behaviour
* Recovery and Deload map into the recovery bucket.
* Taper remains separate.
* Taper may preserve selective intensity.
* Taper may permit controlled sharpening when event form is projected to be too fresh.

### Governing Principle

```text
ADE = CAN
Phase and event governance = SHOULD
```

Example:

```text
Can: continue productive loading
Should: recover and consolidate adaptation
```

This is not a contradiction. It preserves the difference between physiological capacity and strategic appropriateness.

## Final Resolution

The final ADE action is classified as:

| Resolution | Meaning |
|---|---|
| `honoured` | ADE and strategic governance agree |
| `honoured_with_sharpening` | ADE is retained with controlled taper sharpening |
| `overridden_by_phase` | Phase or event governance overrides the ADE base directive |
| `historical_only` | The report is historical and not valid as current tactical guidance |

## Semantic Output

The current coaching pipeline exposes:

```text
performance_intelligence
energy_system_progression
actions
training_guidance
decision_context
phase_alignment
event_targets
future_forecast
future_actions
```

The semantic layer preserves computed outputs and adds structured context for rendering.

It does not recompute Performance Intelligence, ESPE, or ADE.

## LLM Responsibility

The LLM is a read-only interpretation layer.

It may:

* Explain the governed result.
* Compare Can versus Should.
* Present the training state clearly.
* Summarise the reasons.
* Suggest a calendar change only through an explicit tool action.

It may not:

* Recalculate metrics.
* Replace classifications.
* Invent missing values.
* Override the ADE result.
* Create an alternative coaching directive.
* Modify the training calendar without explicit execution.

## Historical Report Safety

Current weekly guidance is only tactical when the report is current.

For stale historical weekly reports, Montis:

* Marks ADE output as `historical_only`.
* Suppresses live event-readiness guidance.
* Removes current taper instructions.
* Reframes the result as historical block analysis.

Historical output describes the state at that time and must not be presented as today's coaching instruction.

## Bottom Line

* Performance Intelligence evaluates how fitness behaves under stress.
* Training State compresses the current condition into `load_accepting` or `recovery_priority`.
* ESPE evaluates whether capability is progressing.
* ADE determines what the athlete can tolerate.
* Phase and event governance determine what the athlete should do.
* The semantic layer preserves the governed result.
* The LLM renders the result without becoming a computational or prescriptive authority.
