"""Structured, provider-neutral cinematic direction contract.

The contract separates creative intent from actual provider capability:
these fields describe what a shot should look/feel like. A host may
compile them into instructions, but must not claim a provider executes a
camera/focus/colour control unless its capability record proves that.
"""

from __future__ import annotations

import math

STANDARD_ID = "CF-CINEMA-1.0"
MOVEMENTS = {
    "static", "pan", "tilt", "dolly-in", "dolly-out", "push-in",
    "pull-back", "tracking", "follow", "crane", "orbit", "handheld",
}
FOCUS_BEHAVIORS = {"locked", "track-subject", "rack-pull", "deep-focus"}
EASINGS = {"linear", "ease-in", "ease-out", "ease-in-out", "natural-handheld"}
PROVENANCE = {
    "EXPLICIT_FROM_USER", "FROM_APPROVED_PROJECT_CANON",
    "INFERRED_FOR_PRODUCTION", "NEEDS_USER_DECISION",
}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def validate_cinematic_direction(direction, shot_id="unknown"):
    """Validate the professional per-shot cinematography contract."""
    prefix = f"shot_direction[{shot_id}].cinematic_direction"
    errors = []
    if not isinstance(direction, dict):
        return [f"{prefix} must be an object"]

    required_text = (
        "emotion", "emotion_to_camera_rationale", "audience_effect",
        "camera_motivation", "camera_start_state", "camera_end_state",
        "camera_timing", "camera_speed", "camera_easing",
        "composition", "lens_intent", "focus_target", "focus_rationale",
        "lighting_source", "lighting_direction", "lighting_quality",
        "fill_strategy", "rim_strategy", "colour_look", "exposure_strategy",
        "highlight_rolloff", "shadow_detail", "skin_tone_reference",
        "skin_tone_protection", "screen_direction", "eyeline_axis",
        "continuity_notes", "photorealism_notes",
    )
    for field in required_text:
        if not _text(direction.get(field)):
            errors.append(f"{prefix}.{field} is required and must be non-empty")

    movement = direction.get("camera_movement")
    if movement not in MOVEMENTS:
        errors.append(f"{prefix}.camera_movement must be one of {sorted(MOVEMENTS)}")
    easing = direction.get("camera_easing")
    if easing not in EASINGS:
        errors.append(f"{prefix}.camera_easing must be one of {sorted(EASINGS)}")
    focus = direction.get("focus_behavior")
    if focus not in FOCUS_BEHAVIORS:
        errors.append(f"{prefix}.focus_behavior must be one of {sorted(FOCUS_BEHAVIORS)}")
    intensity = direction.get("emotional_intensity")
    if isinstance(intensity, bool) or not isinstance(intensity, int) or not 0 <= intensity <= 10:
        errors.append(f"{prefix}.emotional_intensity must be an integer from 0 to 10")
    focal = direction.get("focal_length_mm")
    if isinstance(focal, bool) or not isinstance(focal, (int, float)) or not math.isfinite(float(focal)) or not 8 <= float(focal) <= 300:
        errors.append(f"{prefix}.focal_length_mm must be finite and between 8 and 300")
    temperature = direction.get("key_light_temperature_kelvin")
    if isinstance(temperature, bool) or not isinstance(temperature, int) or not 1800 <= temperature <= 12000:
        errors.append(f"{prefix}.key_light_temperature_kelvin must be an integer from 1800 to 12000")
    white_balance = direction.get("white_balance_kelvin")
    if isinstance(white_balance, bool) or not isinstance(white_balance, int) or not 1800 <= white_balance <= 12000:
        errors.append(f"{prefix}.white_balance_kelvin must be an integer from 1800 to 12000")
    provenance = direction.get("provenance")
    if provenance not in PROVENANCE:
        errors.append(f"{prefix}.provenance is missing or invalid")
    if movement == "static" and direction.get("camera_start_state") != direction.get("camera_end_state"):
        errors.append(f"{prefix}: a static camera must keep the same start and end state")
    if (movement in MOVEMENTS - {"static"}
            and _text(direction.get("camera_start_state"))
            and direction.get("camera_start_state") == direction.get("camera_end_state")):
        errors.append(f"{prefix}: a moving camera must define distinct start and end states")
    if focus == "rack-pull" and not _text(direction.get("focus_transition_target")):
        errors.append(f"{prefix}.focus_transition_target is required for rack-pull")
    if not isinstance(direction.get("natural_skin_texture"), bool) or not direction.get("natural_skin_texture"):
        errors.append(f"{prefix}.natural_skin_texture must be true")
    if not isinstance(direction.get("no_waxy_skin"), bool) or not direction.get("no_waxy_skin"):
        errors.append(f"{prefix}.no_waxy_skin must be true")
    if not isinstance(direction.get("no_beauty_filter"), bool) or not direction.get("no_beauty_filter"):
        errors.append(f"{prefix}.no_beauty_filter must be true")
    return errors


def render_cinematic_direction(direction):
    """Render an already validated contract into a concise shot brief."""
    errors = validate_cinematic_direction(direction)
    if errors:
        raise ValueError("invalid cinematic direction: " + "; ".join(errors))
    d = direction
    return (
        f"Emotional beat: {d['emotion']} (intensity {d['emotional_intensity']}/10); "
        f"camera rationale: {d['emotion_to_camera_rationale']}. "
        f"Camera: {d['camera_movement']} from {d['camera_start_state']} "
        f"to {d['camera_end_state']}; timing {d['camera_timing']}, "
        f"speed {d['camera_speed']}, easing {d['camera_easing']}; "
        f"motivation: {d['camera_motivation']}. "
        f"Composition: {d['composition']}; lens {d['focal_length_mm']}mm, "
        f"{d['lens_intent']}. "
        f"Focus: {d['focus_behavior']} on {d['focus_target']}; "
        f"{d['focus_rationale']}"
        + (f"; transition target {d['focus_transition_target']}"
           if d.get("focus_transition_target") else "")
        + ". "
        f"Lighting: {d['lighting_source']}, from {d['lighting_direction']}, "
        f"{d['lighting_quality']}; fill {d['fill_strategy']}; "
        f"rim {d['rim_strategy']}; key temperature "
        f"{d['key_light_temperature_kelvin']}K. "
        f"Colour grade: {d['colour_look']}; white balance "
        f"{d['white_balance_kelvin']}K; exposure {d['exposure_strategy']}; "
        f"highlights {d['highlight_rolloff']}; shadows {d['shadow_detail']}; "
        f"protect natural skin tone: {d['skin_tone_reference']}; "
        f"{d['skin_tone_protection']}. "
        f"Continuity: screen direction {d['screen_direction']}; "
        f"eyeline axis {d['eyeline_axis']}; {d['continuity_notes']}. "
        f"Photorealism: {d['photorealism_notes']}; natural skin texture, "
        "no waxy/plastic skin, no beauty filter, preserve realistic pores "
        "and fine detail."
    )


__all__ = ["STANDARD_ID", "validate_cinematic_direction",
           "render_cinematic_direction"]
