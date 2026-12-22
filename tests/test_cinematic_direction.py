#!/usr/bin/env python3
"""CF-CINEMA-1.0 structured professional shot-direction tests.

Verifies per-shot emotional camera motivation, lens/focus transitions,
lighting, colour/skin protection, continuity, schema integration and
provider-neutral task handoff. No media provider is called.
"""

import copy
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from runtime import cinematic_direction as cd  # noqa: E402
from runtime.production_orchestrator import validate_production_analysis  # noqa: E402
from runtime import task_compiler as tc  # noqa: E402
import test_task_compiler as compiler_tests  # noqa: E402

checks = 0
failures = []


def check(name, condition, detail=""):
    global checks
    checks += 1
    if condition:
        print(f"PASS {name}")
    else:
        failures.append(name)
        print(f"FAIL {name} {detail}")


def direction(**overrides):
    value = {
        "emotion": "contained fear turning into resolve",
        "emotional_intensity": 7,
        "emotion_to_camera_rationale": "A restrained push-in makes the choice feel increasingly personal without sensationalising the fear.",
        "audience_effect": "The audience feels the protagonist commit to the decision.",
        "camera_movement": "push-in",
        "camera_motivation": "Move closer as the character shifts from hesitation to action.",
        "camera_start_state": "medium close-up at eye level, composed with breathing room",
        "camera_end_state": "tight close-up with eyes held in the upper third",
        "camera_timing": "begins after the breath, completes on the decision beat",
        "camera_speed": "slow, controlled, approximately one focal plane of travel",
        "camera_easing": "ease-in-out",
        "composition": "rule-of-thirds with clean negative space toward eyeline",
        "focal_length_mm": 50,
        "lens_intent": "natural perspective with gentle background separation",
        "focus_target": "the protagonist's near eye",
        "focus_behavior": "rack-pull",
        "focus_rationale": "Shift attention from the uncertain hand to the decisive eye movement.",
        "focus_transition_target": "from the hand on the river stone to the protagonist's near eye",
        "lighting_source": "soft morning skylight with motivated warm bounce from riverbank",
        "lighting_direction": "key from camera-left at a 45-degree angle",
        "lighting_quality": "large diffused source, soft but directional",
        "fill_strategy": "low-ratio natural bounce preserving facial shape",
        "rim_strategy": "subtle environmental edge separation, never an artificial halo",
        "key_light_temperature_kelvin": 5400,
        "colour_look": "restrained naturalistic morning grade, warm highlights and neutral shadows",
        "white_balance_kelvin": 5200,
        "exposure_strategy": "protect skin highlights and preserve detail in bright water reflections",
        "highlight_rolloff": "soft shoulder with no clipped facial highlights",
        "shadow_detail": "retain natural shadow texture without lifting blacks into grey",
        "skin_tone_reference": "approved character reference under neutral light",
        "skin_tone_protection": "preserve believable undertone and hue across key/fill changes; no orange/magenta cast",
        "screen_direction": "character maintains left-to-right screen travel",
        "eyeline_axis": "match the established riverbank eyeline axis",
        "continuity_notes": "preserve hand prop position, gaze direction, hair and wardrobe continuity across the cut",
        "photorealism_notes": "natural pores, fine facial detail, plausible motion blur and physically coherent reflections",
        "natural_skin_texture": True,
        "no_waxy_skin": True,
        "no_beauty_filter": True,
        "provenance": "INFERRED_FOR_PRODUCTION",
    }
    value.update(overrides)
    return value


def main():
    # Contract-level validation and explicit semantic failure cases.
    valid = direction()
    check("CF-CINEMA-valid-direction", cd.validate_cinematic_direction(valid) == [])
    brief = cd.render_cinematic_direction(valid)
    check("CF-CINEMA-rendered-brief-has-emotion-camera-focus",
          "camera rationale" in brief and "rack-pull" in brief
          and "near eye" in brief)
    check("CF-CINEMA-rendered-brief-has-colour-skin-protection",
          "Colour grade" in brief and "skin tone" in brief
          and "no beauty filter" in brief.lower())
    check("CF-CINEMA-rack-pull-needs-transition-target",
          any("focus_transition_target" in e for e in
              cd.validate_cinematic_direction(
                  direction(focus_transition_target=None))))
    check("CF-CINEMA-static-camera-has-fixed-state",
          any("static camera" in e for e in
              cd.validate_cinematic_direction(direction(
                  camera_movement="static", camera_end_state="different"))))
    check("CF-CINEMA-moving-camera-has-distinct-end-state",
          any("distinct start and end" in e for e in
              cd.validate_cinematic_direction(direction(
                  camera_movement="push-in",
                  camera_end_state="medium close-up at eye level, composed with breathing room"))))
    check("CF-CINEMA-natural-skin-required",
          any("no_waxy_skin" in e for e in
              cd.validate_cinematic_direction(direction(no_waxy_skin=False))))
    check("CF-CINEMA-unsupported-focus-behavior-rejected",
          bool(cd.validate_cinematic_direction(direction(focus_behavior="autofocus"))))

    # Production analysis opt-in validates every shot's full contract.
    analysis = compiler_tests.short_analysis()
    analysis["cinematography_standard"] = cd.STANDARD_ID
    for item in analysis["shot_direction"]:
        item["cinematic_direction"] = direction()
    errors = validate_production_analysis(analysis)
    check("CF-CINEMA-production-analysis-all-shots-valid", not errors, str(errors[:5]))

    broken = copy.deepcopy(analysis)
    broken["shot_direction"][0]["cinematic_direction"].pop("skin_tone_protection")
    broken_errors = validate_production_analysis(broken)
    check("CF-CINEMA-production-analysis-rejects-missing-skin-protection",
          any("skin_tone_protection" in e for e in broken_errors),
          str(broken_errors[:5]))

    # JSON schema validation keeps the opt-in contract discoverable to hosts.
    try:
        import jsonschema
        with open(os.path.join(ROOT, "schemas", "production-analysis.json"),
                  encoding="utf-8") as handle:
            schema = json.load(handle)
        jsonschema.Draft202012Validator(schema).validate(analysis)
        check("CF-CINEMA-json-schema-validates-standard", True)
        invalid_schema_errors = list(jsonschema.Draft202012Validator(schema).iter_errors(broken))
        check("CF-CINEMA-json-schema-rejects-missing-required-field",
              any("skin_tone_protection" in str(e.message)
                  or "skin_tone_protection" in str(list(e.path))
                  for e in invalid_schema_errors))
    except Exception as exc:  # pragma: no cover - reports optional dependency
        check("CF-CINEMA-json-schema-validation", False,
              f"{type(exc).__name__}: {exc}")

    # End-to-end task handoff: the video packet carries the detailed
    # cinematography and adds non-optional QC acceptance checks.
    session = compiler_tests.fresh_session()
    try:
        package = tc.compile_task_package(
            session, compiler_tests.job(), compiler_tests.bundle(session),
            analysis, voice_kinds=compiler_tests.voice_kinds())
        videos = [p for p in package["packets"]
                  if p.get("task_type") == "video-generation"]
        check("CF-CINEMA-video-task-packet-generated", len(videos) == 2,
              f"video_packets={len(videos)}")
        for index, packet in enumerate(videos):
            instruction = packet.get("canonical_instruction", "")
            acceptance = (packet.get("expected") or {}).get("acceptance_checks", [])
            qc = packet.get("qc_conditions", [])
            check(f"CF-CINEMA-video-{index + 1}-instruction-includes-motivated-camera",
                  "camera rationale" in instruction and "rack-pull" in instruction)
            check(f"CF-CINEMA-video-{index + 1}-qc-includes-skin-colour",
                  any("skin tones" in item for item in acceptance + qc)
                  and any("natural skin texture" in item for item in acceptance + qc))
        check("CF-CINEMA-compiled-package-valid",
              tc.validate_task_package(package) == [])
    except Exception as exc:  # noqa: BLE001
        check("CF-CINEMA-compiler-integration", False,
              f"{type(exc).__name__}: {exc}")

    print(f"\n{checks} checks, {len(failures)} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
