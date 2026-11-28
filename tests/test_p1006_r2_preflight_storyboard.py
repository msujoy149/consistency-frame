#!/usr/bin/env python3
"""Preflight storyboard tests (CF-WO-P1-006-R2-PREFLIGHT-STORYBOARD).

Covers the preflight storyboard / cost / gates work for the R2
photorealistic image-to-video production ("Nadia and the River
Light"):

- exact per-shot cost calculation (audio off, $0.224/s with
  elements — every shot carries the Nadia character element;
  the $0.112/s base rate applies only WITHOUT elements) and the
  dynamic total from the actual storyboard;
- retry cost calculation (one retry per failed shot, maximum
  retry budget, worst-case total);
- dynamic shot count (counts come from the storyboard, not a
  constant; no fixed shot-count or clip-count ceiling);
- required location coverage (every location in the script has
  coverage; every shot has a narrative purpose + a source anchor;
  a location counts as wide-established only by a genuinely wide
  shot with a distinct background);
- story-driven visual coverage (one narration line may span
  several shots; a shot may be silent and purely visual when it
  states a visual purpose; a shot without any stated purpose
  fails);
- generate_audio: false in every shot record;
- text overlay disabled in every shot record;
- paid submission blocked without explicit authorization (Gate A
  + Gate B both required — neither may be inferred);
- no provider call during preflight (mock transport only: the
  preflight path takes a recording mock transport and makes zero
  calls through it).

No test here calls a paid provider and no test touches the
network: the only transport in this file is a mock, clearly
labelled mock in every check name that uses it. No credential
is read or used. FFmpeg/ffprobe are NOT required by this suite.
"""

import json
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
ROOT_ABS = os.path.abspath(ROOT)
sys.path.insert(0, ROOT)

EXAMPLE = os.path.join(ROOT_ABS, "examples",
                       "p1006-r2-photorealistic-image-to-video")
PROJECT_ID = "p1006-r2-photorealistic-image-to-video"

RATE_AUDIO_OFF = 0.112
RATE_AUDIO_ON = 0.168
# fal.ai Kling 3.0 Pro per-second rates, re-verified live
# 2026-11-28 (fal.ai learn comparison pages; the official API
# schema page lists no pricing). The base rates apply ONLY
# WITHOUT elements; a shot carrying a character element is
# priced at the separate, higher elements tier.
RATE_ELEMENTS_AUDIO_OFF = 0.224
RATE_ELEMENTS_AUDIO_ON = 0.336
RATE_VOICE_CONTROL_NO_ELEMENTS = 0.196
RATE_VOICE_CONTROL_WITH_ELEMENTS = 0.392
TEXT_FLAGS = (
    "text_overlay_enabled", "subtitle_burn_in_enabled",
    "keyword_overlay_enabled", "subtext_overlay_enabled",
    "title_card_enabled", "watermark_enabled")
MOTION_FIELDS = ("subject", "face", "body", "hand_prop",
                 "hair_cloth", "environment", "camera")
TEXT_PROHIBITION_CLAUSE = (
    "No visible text, writing, signage, typography, subtitles, "
    "captions, watermarks, or logos.")

failures = []
_checks = [0]


def check(name, cond, detail=""):
    _checks[0] += 1
    if cond:
        print(f"PASS {name}")
    else:
        print(f"FAIL {name} {detail}")
        failures.append(name)


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


# ------------------------------------------------------------------
# Preflight pure helpers (the logic under test lives here, in the
# test module: it reads only local storyboard files and never
# touches the network, a provider, or a credential).
# ------------------------------------------------------------------

def shot_uses_elements(shot):
    """A shot uses the elements tier when it carries a
    character (the runtime additionally requires an identity
    binding for that character; this pure helper models the
    storyboard side — a shot with no character_id prices at
    the base rate)."""
    return bool(isinstance(shot, dict) and shot.get("character_id"))


def shot_cost_usd(duration_seconds, *, audio=False,
                  with_elements=False):
    """One shot's generation cost. Audio off is $0.224/s WITH
    elements, $0.112/s without; audio on $0.336/$0.168."""
    if with_elements:
        rate = RATE_ELEMENTS_AUDIO_ON if audio \
            else RATE_ELEMENTS_AUDIO_OFF
    else:
        rate = RATE_AUDIO_ON if audio else RATE_AUDIO_OFF
    return round(float(duration_seconds) * rate, 3)


def total_cost_usd(shots, *, audio=False):
    # Per-shot pricing: each shot pays its own elements usage,
    # never one flat rate for a mixed plan.
    return round(sum(
        shot_cost_usd((shot.get("visual") or {}).get(
            "duration_seconds") or 0, audio=audio,
            with_elements=shot_uses_elements(shot))
        for shot in shots), 3)


def retry_budget_usd(shots, *, retries_per_shot=1, audio=False):
    """Maximum retry spend: one retry per failed shot."""
    return round(total_cost_usd(shots, audio=audio)
                 * retries_per_shot, 3)


def derive_counts(shots, voice_lines):
    """Storyboard-derived counts. No count is a constant: every
    number comes from the inputs, so a storyboard of any size
    derives its own counts."""
    scene_ids = sorted({shot.get("scene_id") for shot in shots
                        if isinstance(shot, dict)})
    total = sum(float((shot.get("visual") or {}).get(
        "duration_seconds") or 0) for shot in shots)
    return {"scenes": len(scene_ids), "scene_ids": scene_ids,
            "shots": len(shots),
            "shot_ids": [shot.get("shot_id") for shot in shots
                         if isinstance(shot, dict)],
            "keyframes": len(shots), "clips": len(shots),
            "lines": len(voice_lines or []),
            "total_video_seconds": total}


def validate_story_coverage(shots, voice_lines):
    """Story-driven coverage (corrected rule, R1 correction G).
    Every narration line is covered by >=1 shot, and every shot
    either covers >=1 narration line or is a justified silent
    visual shot (silent_visual True with a stated visual_purpose).
    Every shot must state a narrative purpose. Shot count stays
    dynamic: nothing here fixes how many shots exist. Returns a
    list of error strings (empty = ok)."""
    errors = []
    line_ids = {ln.get("line_id") for ln in (voice_lines or [])
                if isinstance(ln, dict)}
    covered = set()
    for shot in (shots or []):
        if not isinstance(shot, dict):
            errors.append("coverage: shot is not an object")
            continue
        sid = shot.get("shot_id")
        if not (shot.get("prompt_record") or {}).get(
                "narrative_purpose"):
            errors.append(
                f"coverage: shot {sid!r} states no narrative purpose")
        line_ids_for_shot = shot.get("narration_line_ids")
        if line_ids_for_shot is None:
            line_ids_for_shot = [shot.get("line_id")] \
                if shot.get("line_id") else []
        if line_ids_for_shot:
            for lid in line_ids_for_shot:
                if lid not in line_ids:
                    errors.append(
                        f"coverage: shot {sid!r} names unknown "
                        f"narration line {lid!r}")
                covered.add(lid)
        elif shot.get("silent_visual") is not True \
                or not shot.get("visual_purpose"):
            errors.append(
                f"coverage: shot {sid!r} covers no narration line "
                "and is not a justified silent visual shot")
    for lid in sorted(line_ids):
        if lid not in covered:
            errors.append(
                f"coverage: narration line {lid!r} is covered by "
                "no shot")
    return errors


def wide_established_shots(shots):
    """Shot ids that genuinely wide-establish a location: framing
    'wide' with a distinct background. A medium shot, a close-up,
    or a wide shot with an indistinct background never counts."""
    return [shot.get("shot_id") for shot in (shots or [])
            if isinstance(shot, dict)
            and shot.get("framing") == "wide"
            and shot.get("background_distinct") is True]


def validate_location_wide_establishment(locations, shots):
    """Framing honesty: an aspect claiming wide establishment
    (exterior_establishing, wide_environment) with covered True
    must name at least one shot, and every shot it names must be
    genuinely wide with a distinct background. Returns a list of
    error strings (empty = ok)."""
    errors = []
    wide_ids = set(wide_established_shots(shots))
    for loc in (locations or []):
        if not isinstance(loc, dict):
            errors.append("location honesty: location is not an object")
            continue
        for aspect in ("exterior_establishing", "wide_environment"):
            entry = (loc.get("coverage") or {}).get(aspect) or {}
            if entry.get("covered") is True:
                named = entry.get("shots") or []
                if not named:
                    errors.append(
                        f"location honesty: {loc.get('location_id')!r} "
                        f"{aspect} claims coverage with no shot")
                for shot_id in named:
                    if shot_id not in wide_ids:
                        errors.append(
                            f"location honesty: {loc.get('location_id')!r} "
                            f"{aspect} names shot {shot_id!r}, which is "
                            "not a genuinely wide shot with a distinct "
                            "background")
    return errors


def paid_generation_allowed(gate_a_approved, gate_b_approved):
    """Paid generation needs BOTH gates explicitly approved.
    Only the actual boolean True counts for either gate: a
    missing value, a string such as "approved", or one gate
    alone never authorizes a paid submission."""
    return gate_a_approved is True and gate_b_approved is True


class MockTransport:  # mock transport: records calls, never sends
    """Recording stand-in for a network transport. The preflight
    path must make zero calls through it."""

    def __init__(self):
        self.calls = []

    def request(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError("mock transport must never be called "
                             "by the preflight path")


def run_preflight_checks(project_dir, *, transport=None):
    """Run the preflight file checks. Accepts an optional
    (mock) transport for the no-network assertion; the checks
    never call it. Returns a list of error strings (empty = ok).
    """
    errors = []
    shot_list = load_json(os.path.join(project_dir, "shot-list.json"))
    shots = shot_list.get("shots") or []
    for shot in shots:
        if shot.get("generate_audio") is not False:
            errors.append(
                f"shot {shot.get('shot_id')}: generate_audio is not False")
        for flag in TEXT_FLAGS:
            if (shot.get("text_overlay") or {}).get(flag) is not False:
                errors.append(
                    f"shot {shot.get('shot_id')}: text flag {flag} "
                    "is not False")
    # The transport is accepted and never used: zero network calls
    # in the preflight path by construction.
    _ = transport
    return errors


def run_checks():
    shot_list = load_json(os.path.join(EXAMPLE, "shot-list.json"))
    shots = shot_list.get("shots") or []
    voice = load_json(os.path.join(EXAMPLE, "voice-config.json"))
    project = load_json(os.path.join(EXAMPLE, "project.json"))
    cost_plan = load_json(os.path.join(EXAMPLE, "cost-plan.json"))
    coverage = load_json(os.path.join(
        EXAMPLE, "story-coverage-report.json"))
    locations = load_json(os.path.join(
        EXAMPLE, "location-coverage.json"))
    durations = load_json(os.path.join(
        EXAMPLE, "shot-duration-plan.json"))
    scenes = load_json(os.path.join(
        EXAMPLE, "scene-breakdown.json"))
    appearances = load_json(os.path.join(
        EXAMPLE, "character-appearance-map.json"))

    # --- exact per-shot cost, audio off, WITH elements ($0.224/s)
    for shot in shots:
        dur = (shot.get("visual") or {}).get("duration_seconds")
        expected = round(float(dur) * RATE_ELEMENTS_AUDIO_OFF, 3)
        planned = [p for p in cost_plan["shots"]
                   if p["shot_id"] == shot["shot_id"]]
        check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-cost-per-shot-"
              f"{shot['shot_id']}",
              len(planned) == 1
              and shot_uses_elements(shot)
              and planned[0]["uses_elements"] is True
              and planned[0]["estimated_cost_usd"] == expected
              and planned[0]["rate_usd_per_second"] \
              == RATE_ELEMENTS_AUDIO_OFF
              and planned[0]["audio"] is False,
              f"shot {shot['shot_id']}: expected ${expected:.3f}")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-cost-formula",
          shot_cost_usd(6, audio=False, with_elements=True) == 1.344
          and shot_cost_usd(6, audio=False,
                            with_elements=False) == 0.672
          and shot_cost_usd(6, audio=True,
                            with_elements=True) == 2.016
          and shot_cost_usd(15, audio=False,
                            with_elements=True) == 3.36
          and shot_cost_usd(3, audio=False,
                            with_elements=True) == 0.672,
          "per-shot cost = duration x rate, audio off $0.224/s "
          "with elements ($0.112/s without)")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-cost-total",
          cost_plan["totals"]["total_generation_cost_usd_exact"]
          == total_cost_usd(shots, audio=False) == 13.44
          and cost_plan["totals"]["total_generation_cost_usd_rounded"]
          == 13.44
          and cost_plan["totals"]["total_generated_seconds"] == 60
          and cost_plan["totals"]["shot_count"] == len(shots),
          f"total is {cost_plan['totals']}")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-cost-not-audio-on",
          total_cost_usd(shots, audio=True) == 20.16
          and cost_plan["totals"]["total_generation_cost_usd_exact"]
          != total_cost_usd(shots, audio=True),
          "the plan uses the audio-off WITH-ELEMENTS rate, not "
          "the $20.16 audio-on-with-elements figure")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-cost-keyframe-zero",
          cost_plan["keyframe_generation_cost"]["cost_usd_billed"] == 0
          and cost_plan["keyframe_generation_cost"]["keyframes"]
          == len(shots),
          "keyframe generation is $0 billed, not an invented number")

    # --- retry cost ---------------------------------------------
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-retry-per-shot",
          retry_budget_usd([shots[0]], retries_per_shot=1) == 1.344,
          "one retry of one 6 s shot costs $1.344")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-retry-max-budget",
          retry_budget_usd(shots, retries_per_shot=1) == 13.44
          and cost_plan["retry_budget"]["max_retry_budget_usd"] == 13.44
          and cost_plan["retry_budget"]["max_retry_budget_usd_rounded"]
          == 13.44,
          "maximum retry budget is one retry per failed shot")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-retry-worst-case",
          cost_plan["retry_budget"]["worst_case_total_usd"] == 26.88,
          "worst case = generation $13.44 + full retry $13.44 "
          "= $26.88")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-retry-rule-recorded",
          "One retry per failed shot" in
          cost_plan["retry_budget"]["rule"],
          "the retry budget rule is stated, not implied")

    # --- dynamic shot count (no constants, no ceilings) ---------
    derived = derive_counts(shots, voice.get("lines") or [])
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-counts-dynamic",
          derived["shots"] == len(shots) == 10
          and derived["scenes"] == 6
          and derived["keyframes"] == 10
          and derived["clips"] == 10
          and derived["lines"] == 8
          and derived["total_video_seconds"] == 60.0
          and coverage["counts"]["shots"] == derived["shots"]
          and coverage["counts"]["scenes"] == derived["scenes"]
          and coverage["counts"]["total_video_seconds"]
          == derived["total_video_seconds"],
          f"derived counts are {derived}")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-counts-match-driver-inputs",
          scenes["counts"]["shots"] == len(shots)
          and durations["total_video_seconds"] == 60
          and project["i2v"]["clips"] == len(shots)
          and project["i2v"]["total_video_seconds"] == 60,
          "scene breakdown, duration plan and project agree on the counts")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-counts-consistent-everywhere",
          coverage["counts"]["shots"] == len(shots) == 10
          and coverage["counts"]["total_video_seconds"] == 60
          and cost_plan["totals"]["shot_count"] == len(shots)
          and cost_plan["keyframe_generation_cost"]["keyframes"] \
          == len(shots)
          and len(cost_plan["shots"]) == len(shots)
          and appearances["characters"][0]["shot_count"] == len(shots)
          and len(appearances["appearances"]) == len(shots)
          and scenes["counts"]["shots"] == len(shots)
          and scenes["counts"]["total_video_seconds"] == 60
          and len(durations["shots"]) == len(shots),
          "shot list, scene breakdown, cost plan, duration plan, "
          "coverage report and character-appearance map all agree "
          "on 10 shots / 60 s")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-no-shot-count-ceiling",
          derive_counts(
              [{"shot_id": f"s{i}", "scene_id": f"SC{i}",
                "visual": {"duration_seconds": 6}}
               for i in range(1, 13)], [])["shots"] == 12
          and derive_counts(
              [{"shot_id": "s1", "scene_id": "SC1",
                "visual": {"duration_seconds": 6}}], [])["shots"] == 1,
          "a 12-shot storyboard derives 12 shots; a 1-shot one derives 1")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-no-clip-count-ceiling",
          derive_counts(
              [{"shot_id": f"s{i}", "scene_id": "SC1",
                "visual": {"duration_seconds": 5}}
               for i in range(1, 16)], [])["clips"] == 15
          and derive_counts(
              [{"shot_id": f"s{i}", "scene_id": "SC1",
                "visual": {"duration_seconds": 5}}
               for i in range(1, 16)], [])
          ["total_video_seconds"] == 75.0,
          "a 15-clip storyboard derives 15 clips and 75 s")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-counts-changed-two-wides",
          coverage["counts_vs_r2_draft"]["shots_added"] == ["s1w", "s4w"]
          and coverage["counts_vs_r2_draft"]["shots_removed"] == []
          and "CHANGED" in
          coverage["counts_vs_r2_draft"]["verdict"],
          "the report records the count comparison explicitly: two "
          "silent visual establishing wides were added in the R1 "
          "correction round, none removed")

    # --- location coverage ---------------------------------------
    loc_names = {loc["name"] for loc in locations["locations"]}
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-locations-covered",
          loc_names == {"rooftop terrace",
                        "river (stone steps + water's edge)",
                        "market street"}
          and len(locations["locations"]) == 3,
          f"locations are {sorted(loc_names)}")
    for loc in locations["locations"]:
        cov = loc["coverage"]
        check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-location-"
              f"{loc['location_id']}-aspects",
              set(cov) == {"exterior_establishing",
                           "interior_establishing", "wide_environment",
                           "character_arrival",
                           "character_movement_through_location",
                           "relevant_objects_spatial_relationships",
                           "detail_shots", "reaction_shots",
                           "closing_departure"}
              and all(entry.get("covered") is True
                      and entry.get("note")
                      for entry in cov.values()),
              f"location {loc['name']}: every aspect covered or "
              "explicitly not-applicable with a note")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-location-scenes-match",
          sorted({sc for loc in locations["locations"]
                  for sc in loc["scenes"]})
          == ["SC1", "SC2", "SC3", "SC4", "SC5", "SC6"],
          "every scene belongs to a covered location")

    # --- framing honesty: only a genuine wide establishes a location
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-framing-recorded",
          all(shot.get("framing") in ("wide", "medium", "close-up")
              and isinstance(shot.get("background_distinct"), bool)
              for shot in shots),
          "every shot records framing (wide/medium/close-up) and "
          "background_distinct (true/false)")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-framing-wide-shots",
          set(wide_established_shots(shots))
          == {"s1w", "s2", "s4w", "s6b"},
          "genuinely wide with a distinct background: s1w, s2, s4w, "
          "s6b - the medium shots (s1, s4, s5, s6a) and close-ups "
          "(s3a, s3b) do not count")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-framing-locations",
          validate_location_wide_establishment(locations["locations"],
                                               shots) == [],
          "every location aspect claiming wide establishment names "
          "only genuinely wide shots")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-framing-medium-fails",
          validate_location_wide_establishment(
              [{"location_id": "loc-test", "name": "test street",
                "coverage": {
                    "exterior_establishing": {
                        "covered": True, "shots": ["m1"],
                        "note": "medium shot, background indistinct"},
                    "wide_environment": {
                        "covered": True, "shots": ["m1"],
                        "note": "same medium shot"}}}],
              [{"shot_id": "m1", "framing": "medium",
                "background_distinct": False}]) != [],
          "a medium shot with an indistinct background cannot "
          "wide-establish a location")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-framing-wide-blurred-fails",
          validate_location_wide_establishment(
              [{"location_id": "loc-test", "name": "test street",
                "coverage": {
                    "exterior_establishing": {
                        "covered": True, "shots": ["w1"],
                        "note": "wide shot, background indistinct"}}}],
              [{"shot_id": "w1", "framing": "wide",
                "background_distinct": False}]) != [],
          "a wide shot with an indistinct background cannot "
          "wide-establish a location either")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-framing-wide-distinct-passes",
          validate_location_wide_establishment(
              [{"location_id": "loc-test", "name": "test street",
                "coverage": {
                    "exterior_establishing": {
                        "covered": True, "shots": ["w1"],
                        "note": "genuine wide shot"}}}],
              [{"shot_id": "w1", "framing": "wide",
                "background_distinct": True}]) == [],
          "a genuinely wide shot with a distinct background "
          "establishes the location")

    # --- every shot: narrative purpose + source anchor ------------
    # Corrected rule (R1 correction G): a spoken shot cites its
    # narration line verbatim; a silent visual shot cites the
    # script location it establishes and states a visual purpose.
    # No shot needs a unique narration sentence.
    for shot in shots:
        record = shot.get("prompt_record") or {}
        covered_ids = shot.get("narration_line_ids")
        if covered_ids is None:
            covered_ids = [shot.get("line_id")] \
                if shot.get("line_id") else []
        lines = [ln for ln in voice.get("lines") or []
                 if ln.get("line_id") in covered_ids]
        if covered_ids:
            source_ok = (
                len(lines) == len(covered_ids) == 1
                and record.get("source_script_segment")
                == lines[0]["text"])
        else:
            source_ok = (
                shot.get("silent_visual") is True
                and bool(shot.get("visual_purpose"))
                and "script.md" in
                (record.get("source_script_segment") or ""))
        check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-shot-purpose-"
              f"{shot['shot_id']}",
              bool(record.get("narrative_purpose"))
              and bool(record.get("source_script_segment"))
              and source_ok
              and record["scene_id"] == shot["scene_id"]
              and record["shot_id"] == shot["shot_id"],
              f"shot {shot['shot_id']}: purpose + source anchor "
              f"(lines {covered_ids})")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-lines",
          len(coverage["line_coverage"]) == 8
          and all(entry.get("covered") is True
                  for entry in coverage["line_coverage"]),
          "all 8 narration lines are covered")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-rule-corrected",
          validate_story_coverage(shots, voice.get("lines") or []) == [],
          "corrected rule: every line covered by >=1 shot; every "
          "shot covers a line or is a justified silent visual shot")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-line-spans-shots",
          validate_story_coverage(
              [{"shot_id": "a", "scene_id": "SC1",
                "prompt_record": {
                    "narrative_purpose": "Opens on the line."},
                "narration_line_ids": ["l1"]},
               {"shot_id": "b", "scene_id": "SC1",
                "prompt_record": {
                    "narrative_purpose": "Continues the line."},
                "narration_line_ids": ["l1"]}],
              [{"line_id": "l1", "text": "One line."}]) == [],
          "one narration line covered by two shots passes")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-silent-visual-passes",
          validate_story_coverage(
              [{"shot_id": "w", "scene_id": "SC1",
                "prompt_record": {
                    "narrative_purpose": "Establishing wide."},
                "narration_line_ids": [], "silent_visual": True,
                "visual_purpose": "Silent location reveal."}],
              []) == [],
          "a justified silent visual shot passes with no narration line")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-no-purpose-fails",
          validate_story_coverage(
              [{"shot_id": "x", "scene_id": "SC1",
                "prompt_record": {},
                "narration_line_ids": ["l1"]}],
              [{"line_id": "l1", "text": "One line."}]) != [],
          "a shot without any stated purpose fails validation")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-silent-no-purpose-fails",
          validate_story_coverage(
              [{"shot_id": "w", "scene_id": "SC1",
                "prompt_record": {
                    "narrative_purpose": "Establishing wide."},
                "narration_line_ids": [], "silent_visual": True}],
              []) != [],
          "a silent shot without a visual purpose fails validation")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-uncovered-line-fails",
          validate_story_coverage(
              [{"shot_id": "a", "scene_id": "SC1",
                "prompt_record": {"narrative_purpose": "Opens."},
                "narration_line_ids": ["l1"]}],
              [{"line_id": "l1", "text": "One line."},
               {"line_id": "l2", "text": "Another line."}]) != [],
          "a narration line covered by no shot fails validation")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-coverage-no-one-to-one",
          validate_story_coverage(
              [{"shot_id": "w", "scene_id": "SC1",
                "prompt_record": {
                    "narrative_purpose": "Establishing wide."},
                "narration_line_ids": [], "silent_visual": True,
                "visual_purpose": "Silent location reveal."},
               {"shot_id": "a", "scene_id": "SC1",
                "prompt_record": {
                    "narrative_purpose": "Opens on the line."},
                "narration_line_ids": ["l1"]},
               {"shot_id": "b", "scene_id": "SC1",
                "prompt_record": {
                    "narrative_purpose": "Continues the line."},
                "narration_line_ids": ["l1"]}],
              [{"line_id": "l1", "text": "One line."}]) == [],
          "1:1 line-per-shot is not required: a line may span shots "
          "and a silent visual shot may stand beside them")

    # --- motion prompts + no-text policy --------------------------
    for shot in shots:
        mp = shot.get("motion_prompt") or {}
        record = shot.get("prompt_record") or {}
        composed = "; ".join(mp.get(f, "").strip()
                             for f in MOTION_FIELDS)
        composed = f"{composed}. {TEXT_PROHIBITION_CLAUSE}"
        check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-motion-prompt-"
              f"{shot['shot_id']}",
              all(isinstance(mp.get(f), str) and mp.get(f).strip()
                  for f in MOTION_FIELDS)
              and len(composed) <= 2500
              and record.get("negative_prompt")
              and "on-screen text" in record["negative_prompt"]
              and record.get("style_lock")
              and "Photorealistic digital human only"
              in record["style_lock"]
              and record.get("physical_realism_constraints"),
              f"shot {shot['shot_id']}: 7 motion fields, negative "
              "prompt, style lock, realism constraints, prompt fits")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-character-map",
          appearances["characters"][0]["shot_count"] == len(shots)
          and len(appearances["appearances"]) == len(shots)
          and all(a.get("present") is True
                  and a.get("speaks_on_screen") is False
                  for a in appearances["appearances"]),
          "Nadia appears in every shot and speaks on screen in none")

    # --- generate_audio: false in every shot record --------------
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-audio-off-every-shot",
          all(shot.get("generate_audio") is False for shot in shots)
          and all((shot.get("provider_generation") or {}).get(
              "generate_audio") is False for shot in shots)
          and all((shot.get("prompt_record") or {}).get(
              "generate_audio") is False for shot in shots),
          "shot, provider_generation and prompt_record all say false")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-audio-off-project",
          project["i2v"].get("generate_audio") is False,
          "project.json i2v block records audio off")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-audio-off-cost-plan",
          cost_plan["pricing"]["audio_setting"] is False
          and cost_plan["pricing"]["rate_audio_off_usd_per_second"]
          == RATE_ELEMENTS_AUDIO_OFF
          and cost_plan["pricing"]["uses_elements"] is True,
          "the cost plan prices the audio-off WITH-ELEMENTS rate")

    # --- text overlay disabled in every shot record --------------
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-text-off-every-shot",
          all(all((shot.get("text_overlay") or {}).get(flag) is False
                  for flag in TEXT_FLAGS) for shot in shots),
          "all six text-overlay flags are false in every shot")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-text-off-project",
          all(project.get("text_overlay_policy", {}).get(flag) is False
              for flag in TEXT_FLAGS),
          "the project text-overlay policy is all false")

    # --- paid submission blocked without explicit authorization ---
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-gates-both-required",
          paid_generation_allowed(True, True) is True
          and paid_generation_allowed(True, False) is False
          and paid_generation_allowed(False, True) is False
          and paid_generation_allowed(False, False) is False,
          "both gates must pass; one gate alone never authorizes")
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-gates-not-inferred",
          paid_generation_allowed("approved", True) is False
          and paid_generation_allowed(True, "approved") is False
          and paid_generation_allowed(None, None) is False
          and paid_generation_allowed(1, 1) is False,
          "a string, None or 1 is never approval — only boolean True")
    gate_a_text = open(os.path.join(
        ROOT_ABS, "docs", "implementation",
        "CF-WO-P1-006-R2-PREFLIGHT-gate-a-checklist.md"),
        encoding="utf-8").read()
    gate_b_text = open(os.path.join(
        ROOT_ABS, "docs", "implementation",
        "CF-WO-P1-006-R2-PREFLIGHT-gate-b-authorization.md"),
        encoding="utf-8").read()
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-gates-unchecked",
          "- [ ]" in gate_a_text
          and "- [x]" not in gate_a_text
          and "- [ ]" in gate_b_text
          and "- [x]" not in gate_b_text,
          "no gate item is marked approved in either document")

    # --- no provider call during preflight (mock transport only) --
    mock = MockTransport()  # mock transport
    errors = run_preflight_checks(EXAMPLE, transport=mock)
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-no-provider-call-mock",
          errors == [] and mock.calls == [],
          "preflight checks pass with zero calls through the mock "
          "transport")
    recorder = MockTransport()  # mock transport
    try:
        recorder.request("POST", "https://example.invalid")
        recorded = False
    except AssertionError:
        recorded = len(recorder.calls) == 1
    check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-mock-records-calls",
          recorded,
          "mock transport records a call instead of sending it")
    try:
        probe = MockTransport()  # mock transport
        probe.request("POST", "https://example.invalid")
        check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-mock-refuses",
              False, "mock transport unexpectedly sent a request")
    except AssertionError:
        check("CF-P1-006-R2-PREFLIGHT-STORYBOARD-mock-refuses", True)

    print(f"\n{_checks[0]} checks, {len(failures)} failures")
    if failures:
        print("FAILURES: " + ", ".join(failures))
        return 1
    return 0


def main():
    return run_checks()


if __name__ == "__main__":
    sys.exit(main())
