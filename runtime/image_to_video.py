#!/usr/bin/env python3
"""Image-to-video (I2V) execution path (CF-WO-P1-006-R2).

A verified source keyframe becomes a genuine video clip only
through a real provider image-to-video execution — never by
animating a still locally. This module is the single place that
path lives:

* source-image validation (path + SHA-256 + size + geometry),
* character-reference permission validation (the keyframe and
  its references may be transmitted only under an explicit
  authorization record),
* provider-specific I2V request building (delegated to the
  provider contract — never a generic payload),
* an AUTHORIZATION GATE (no paid submission without an explicit
  authorization record),
* idempotency + uncertain-submission protection (never
  auto-resend when a submission's status is unknown),
* async polling + retrieval through the existing secure URL
  policy (the adapter does the download; this module verifies
  what came back),
* generated-clip verification (file type, size, duration,
  resolution, codec, video stream present),
* elements conditioning (one approved identity binding per
  recurring character — frontal + 1-3 angle references, the
  same references on every shot with that character, none on
  a shot without it; a missing or pending reference BLOCKS
  the plan), with the provider-specific GCS output policy
  (``storage.googleapis.com/falserverless/`` only, plus the
  fal CDN v3 origin where actually used) and the retention
  headers (``X-Fal-Store-IO: 0`` + the fal CDN v3
  lifecycle/ACL header; ZDR UNCONFIRMED, never claimed),
* post-generation character-drift review records (human
  review of real generated frames; no fake verdict),
* motion validation by frame sampling (static repeated frames
  and camera-only movement are REJECTED — a zoom or pan over a
  still is not image-to-video),
* text-overlay prohibition (all six overlay flags must be
  False; prompts carry a no-visible-text clause; on-screen text
  detection is human review only — no OCR claim is made),
* execution planning (a plan is BLOCKED, never silently
  degraded, when authorization or a keyframe is missing).

FFmpeg is used here only for probing, frame sampling, and the
technical conversions the assembly stage performs — never as
the I2V substitute. The still-zoompan fallback is disabled for
this project's required clips: the R2 driver fails closed
(BLOCKED, no fake MP4) when no authorized real execution
exists.

Standard library only, plus ffprobe/ffmpeg as external tools
(the same tools the rest of the runtime already requires).
No provider is called by importing this module; execution
happens only through :func:`execute_i2v_plan`, which refuses
to run a BLOCKED plan.
"""

import base64
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from runtime import production_assets as pa
from runtime.provider_contracts import (
    FAL_ZDR_STATUS, fal_retention_truth_table, get_contract,
    validate_fal_video_elements)

PROVIDER_ID = "provider-fal-video"
MODEL_ID = "fal-ai/kling-video/v3/pro/image-to-video"
OPERATION = "image-to-video"

# ZDR status for this endpoint (fal.ai: ZDR is NOT enabled by
# default, requires sales-team confirmation, is NOT a single
# setting). This runtime never claims ZDR; see
# runtime.provider_contracts.fal_retention_truth_table().
ZDR_STATUS = FAL_ZDR_STATUS

# fal.ai Kling 3.0 Pro 1080p list prices, checked 2026-11-28
# (fal.ai learn pages — see RATE_SOURCE). Used ONLY for the
# cost estimate in the execution plan and the written
# authorization request — never billed, never charged here.
# Image-to-video WITH elements is a separate, HIGHER tier
# than without elements: $0.224/s audio off with elements,
# against $0.112/s audio off without elements. Voice control
# is recorded in the table but has no code path using it in
# this production (generate_audio is false, no voice control).
FAL_KLING_3_PRO_USD_PER_SECOND = {
    # Without elements: audio off / audio on / voice control.
    "without_elements": {
        "audio_off": 0.112,
        "audio_on": 0.168,
        "voice_control": 0.196,
    },
    # With elements: audio off / audio on / voice control.
    "with_elements": {
        "audio_off": 0.224,
        "audio_on": 0.336,
        "voice_control": 0.392,
    },
}
RATE_SOURCE = (
    "fal.ai list prices, checked 2026-11-28: "
    "https://fal.ai/learn/tools/kling-3-0-pro-vs-sora-2-pro "
    "(comparison table: with elements $0.224/s audio off, "
    "$0.336/s audio on; base without elements $0.112/s audio "
    "off, $0.168/s audio on, $0.196/s with voice control) and "
    "https://fal.ai/learn/tools/seedance-2-0-vs-kling-3-0 "
    "(image-to-video with elements $0.224/$0.336/$0.392 per "
    "second; without elements $0.112/$0.168/$0.196). The "
    "official API schema page (https://fal.ai/models/fal-ai/"
    "kling-video/v3/pro/image-to-video/api) lists no pricing.")


def kling_3_pro_rate_usd_per_second(*, generate_audio,
                                    with_elements,
                                    voice_control=False):
    """Kling 3.0 Pro per-second rate for one shot.

    ``with_elements`` selects the with-elements tier
    ($0.224/s audio off, $0.336/s audio on, $0.392/s voice
    control) over the base tier ($0.112/s audio off, $0.168/s
    audio on, $0.196/s voice control). Voice control is
    recorded here but has no caller in this production.
    """
    tier = FAL_KLING_3_PRO_USD_PER_SECOND[
        "with_elements" if with_elements else "without_elements"]
    if voice_control:
        return tier["voice_control"]
    return tier["audio_on" if generate_audio else "audio_off"]

# The six on-screen-text flags. Every one must be exactly False.
TEXT_OVERLAY_FLAGS = (
    "text_overlay_enabled",
    "subtitle_burn_in_enabled",
    "keyword_overlay_enabled",
    "subtext_overlay_enabled",
    "title_card_enabled",
    "watermark_enabled",
)
TEXT_OVERLAY_POLICY = {flag: False for flag in TEXT_OVERLAY_FLAGS}
TEXT_PROHIBITION_CLAUSE = (
    "No visible text, writing, signage, typography, subtitles, "
    "captions, watermarks, or logos.")

# Motion-prompt structure: every field is a separate movement
# specification. The composed provider prompt joins them in
# this order, then appends the text-prohibition clause.
MOTION_PROMPT_FIELDS = (
    "subject",
    "face",
    "body",
    "hand_prop",
    "hair_cloth",
    "environment",
    "camera",
)
MOTION_PROMPT_MAX_CHARS = 2500

# fal.ai Kling v3 Pro start-image limits (official OpenAPI
# schema, read 2026-11-28): <=50 MB, >=300x300 px, aspect
# 0.40-2.50. Codec names are ffprobe codec_name values.
START_IMAGE_MAX_BYTES = 50 * 1024 * 1024
START_IMAGE_MIN_PIXELS = 300
START_IMAGE_CODECS = {
    "png": "image/png",
    "mjpeg": "image/jpeg",
    "webp": "image/webp",
}

# Provider duration enum for this endpoint (fal.ai Kling v3
# Pro image-to-video): whole seconds, 3-15 inclusive. A shot
# duration outside this enum is never silently transformed —
# the execution plan BLOCKS with an exact reason.
PROVIDER_DURATION_MIN_SECONDS = 3
PROVIDER_DURATION_MAX_SECONDS = 15

# Keyframe-orientation tolerance (absolute aspect-ratio
# difference). A one-pixel rounding error on a 1080x1920
# frame shifts the ratio by about 0.0005, so 0.005 absorbs
# small rounding / cropping differences, while the nearest
# distinct standard ratio (5:9 = 0.5556, 0.0069 away from
# 9:16 = 0.5625) is still rejected — as is every other
# standard ratio (1:1, 4:3, 16:9). A non-conforming image is
# never stretched or cropped to fit: it BLOCKS the plan and
# no auto-conversion is implemented.
OUTPUT_PROFILE_ASPECT_TOLERANCE = 0.005

# Motion-detection thresholds. These are DETECTION thresholds
# on measured mean absolute pixel differences (0-255 scale over
# 64x36 grayscale frames) — not motion-quality scores, and no
# numeric motion or realism score is ever produced from them.
# A pair of sampled frames whose whole-frame difference is
# below STILL_THRESHOLD is treated as unchanged; a centre-region
# difference at or above SUBJECT_THRESHOLD is treated as
# subject-region change; a border-region difference at or above
# CAMERA_THRESHOLD with a still centre is treated as edge-only
# movement (the signature of a zoom over a still). A pure
# translation (pan) is detected separately: when some non-zero
# pixel shift explains the frame pair (residual below
# STILL_THRESHOLD), the change is a rigid camera move, not
# subject motion. The final gate is always human visual review
# of the actual clip — this analysis only rejects the failure
# modes named in the work order (repeated still, camera-only).
STILL_THRESHOLD = 1.0
SUBJECT_THRESHOLD = 3.0
CAMERA_THRESHOLD = 3.0
SAMPLE_WIDTH = 64
SAMPLE_HEIGHT = 36
SHIFT_SEARCH = 4


class ImageToVideoError(ValueError):
    """I2V failure carrying a failure-classification code."""

    def __init__(self, message, code="validation-failed"):
        super().__init__(message)
        self.code = code


# Sentinel for a required keyword argument that was not
# supplied. A missing planned value or expected plan hash is
# never silently replaced by a permissive default: the
# authorization check fails instead.
_MISSING = object()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_money(value, display_name, errors) -> Decimal | None:
    """Parse a monetary value to Decimal, or append an error.

    Accepts int, float, str and Decimal; rejects booleans,
    None, non-numeric values, NaN/infinity and negatives.
    Floats go through ``Decimal(str(value))`` so 0.1 stays
    0.1 instead of its binary expansion. Returns None on
    error (the caller must not use the value).
    """
    if isinstance(value, bool) or value is None:
        errors.append(
            f"{display_name} is missing or not a number: a "
            "monetary limit must be an explicit non-negative "
            "amount")
        return None
    try:
        if isinstance(value, Decimal):
            amount = value
        elif isinstance(value, int):
            amount = Decimal(value)
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise InvalidOperation("non-finite")
            amount = Decimal(str(value))
        elif isinstance(value, str):
            amount = Decimal(value.strip())
        else:
            errors.append(
                f"{display_name} {value!r} is not a monetary "
                "amount")
            return None
    except (InvalidOperation, ValueError, ArithmeticError):
        errors.append(
            f"{display_name} {value!r} is not a valid monetary "
            "amount")
        return None
    if not amount.is_finite():
        errors.append(
            f"{display_name} {value!r} is not a finite monetary "
            "amount")
        return None
    if amount < 0:
        errors.append(
            f"{display_name} is negative ({amount}): monetary "
            "limits must be zero or more")
        return None
    return amount


def _parse_nonneg_number(value, display_name,
                         errors) -> Decimal | None:
    """Parse a non-negative numeric value to Decimal."""
    if isinstance(value, bool) or value is None:
        errors.append(
            f"{display_name} is missing or not a number: it must "
            "be an explicit non-negative number")
        return None
    if isinstance(value, (int, float, Decimal)):
        if isinstance(value, float) and not math.isfinite(value):
            errors.append(
                f"{display_name} {value!r} is not a finite number")
            return None
        try:
            amount = value if isinstance(value, Decimal) \
                else Decimal(str(value))
        except (InvalidOperation, ValueError):
            errors.append(
                f"{display_name} {value!r} is not a valid number")
            return None
        if not amount.is_finite() or amount < 0:
            errors.append(
                f"{display_name} {value!r} must be a finite "
                "non-negative number")
            return None
        return amount
    errors.append(
        f"{display_name} {value!r} is not a number")
    return None


def _parse_nonneg_int(value, display_name, errors):
    """Parse a non-negative integer count (booleans rejected)."""
    if isinstance(value, bool) or not isinstance(value, int):
        errors.append(
            f"{display_name} {value!r} is not an integer count: "
            "it must be an explicit non-negative integer")
        return None
    if value < 0:
        errors.append(
            f"{display_name} is negative ({value}): counts must "
            "be zero or more")
        return None
    return value


def _decimal_or_none(value):
    """Best-effort Decimal parse for ledger cost storage."""
    if value is None:
        return None
    errors: list[str] = []
    return _parse_money(value, "cost", errors)


def _hash_material_value(value):
    """Return deterministic, non-sensitive material for request hashing.

    Image data URIs are represented by their decoded-byte SHA-256 and
    MIME type; their Base64 payload is never copied into a hash record,
    diagnostic, or log. URLs are hashed too, so element transport values
    are covered without disclosing them in a plan-hash debug structure.
    """
    if isinstance(value, Decimal):
        return {"$decimal": format(value, "f")}
    if isinstance(value, str):
        if value.startswith("data:") and "," in value:
            header, payload = value.split(",", 1)
            try:
                raw = base64.b64decode(payload, validate=True)
            except (ValueError, base64.binascii.Error):
                return {"$invalid_data_uri_sha256": hashlib.sha256(
                    value.encode("utf-8")).hexdigest()}
            return {"$data_uri": header,
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "bytes": len(raw)}
        if value.startswith(("https://", "http://")):
            return {"$url_sha256": hashlib.sha256(
                value.encode("utf-8")).hexdigest()}
        return value
    if isinstance(value, dict):
        return {str(key): _hash_material_value(value[key])
                for key in sorted(value, key=lambda item: str(item))}
    if isinstance(value, (list, tuple)):
        return [_hash_material_value(item) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    raise TypeError(
        f"unsupported plan-hash value type: {type(value).__name__}")


def compute_plan_hash(project_id, provider_id, model, operation,
                      generations, *, output_profile=None,
                      scope_asset_ids=None) -> str:
    """Deterministic identity of the complete effective I2V plan.

    In addition to shot/prompt/duration/cost, this hash covers the
    output profile, asset scope, keyframe identity, element reference
    content, expected dimensions, provider pricing tier, idempotency
    identity and optional request options. Image bytes and URLs are
    represented by digests so the material does not expose them.
    """
    material_generations = []
    fields = (
        "shot_id", "keyframe_file", "keyframe_sha256", "prompt",
        "duration_seconds", "generate_audio", "uses_elements",
        "rate_usd_per_second", "estimated_cost_usd", "expected_width",
        "expected_height", "idempotency_key", "negative_prompt",
        "cfg_scale", "provider_request_options")
    for generation in generations or []:
        if not isinstance(generation, dict):
            material_generations.append(None)
            continue
        item = {field: generation.get(field) for field in fields}
        item["elements"] = _hash_material_value(
            generation.get("elements"))
        material_generations.append(_hash_material_value(item))
    canonical = json.dumps(
        {"project_id": project_id, "provider": provider_id,
         "model": model, "operation": operation,
         "output_profile": _hash_material_value(output_profile),
         "scope_asset_ids": sorted(set(scope_asset_ids or [])),
         "generations": material_generations},
        sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_authorization_fingerprint(authorization) -> str | None:
    """Fingerprint the independently supplied approval record.

    This binds executor input to the exact approval snapshot used by the
    plan builder. It is not a digital signature: the approval source must
    remain a trusted caller-controlled record.
    """
    if not isinstance(authorization, dict):
        return None
    fields = (
        "authorized_by", "provider_id", "model", "operation",
        "max_generations", "max_total_spend_usd",
        "max_retry_spend_usd", "max_generated_seconds",
        "max_billable_attempts", "plan_hash", "scope", "expires_at")
    material = {field: authorization.get(field) for field in fields}
    canonical = json.dumps(_hash_material_value(material), sort_keys=True,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _execution_plan_authorization(plan, authorization):
    """Recompute and validate every material execution/authorization fact."""
    errors: list[str] = []
    if not isinstance(plan, dict) or plan.get("status") != "READY":
        return ["execution plan is not READY"]
    if plan.get("provider_id") != PROVIDER_ID:
        errors.append("execution plan provider_id is not the approved fal provider")
    if plan.get("model") != MODEL_ID:
        errors.append("execution plan model is not the approved Kling v3 Pro model")
    if plan.get("operation") != OPERATION:
        errors.append("execution plan operation does not match the authorized I2V operation")
    project_id = plan.get("project_id")
    if not isinstance(project_id, str) or not project_id:
        errors.append("execution plan project_id is missing")

    generations = plan.get("generations")
    if not isinstance(generations, list) or not generations:
        errors.append("execution plan has no generation entries")
        generations = []
    shot_ids = [g.get("shot_id") for g in generations
                if isinstance(g, dict)]
    if len(shot_ids) != len(generations) or any(
            not isinstance(item, str) or not item for item in shot_ids):
        errors.append("every generation must have a non-empty shot_id")
    if len(set(shot_ids)) != len(shot_ids):
        errors.append("execution plan contains duplicate shot ids")

    raw_profile = plan.get("output_profile")
    profile = None
    if raw_profile is None:
        errors.append("paid I2V execution requires an explicit output_profile")
    else:
        try:
            profile = validate_output_profile(raw_profile)
        except ImageToVideoError as exc:
            errors.append(f"output_profile: {exc}")

    durations = []
    costs = []
    retry_reserve = Decimal("0")
    rates = []
    for generation in generations:
        if not isinstance(generation, dict):
            continue
        shot_id = generation.get("shot_id") or "unknown-shot"
        prompt = generation.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2500:
            errors.append(f"shot {shot_id}: effective prompt is missing or exceeds 2500 characters")
        duration = generation.get("duration_seconds")
        duration_errors = validate_shot_duration(duration)
        if duration_errors:
            errors.extend(f"shot {shot_id}: {item}" for item in duration_errors)
            continue
        durations.append(int(duration))
        audio = generation.get("generate_audio")
        elements_flag = generation.get("uses_elements")
        if not isinstance(audio, bool):
            errors.append(f"shot {shot_id}: generate_audio must be an explicit boolean")
            continue
        if not isinstance(elements_flag, bool):
            errors.append(f"shot {shot_id}: uses_elements must be an explicit boolean")
            continue
        elements = generation.get("elements")
        if elements_flag:
            if not isinstance(elements, list) or not elements:
                errors.append(f"shot {shot_id}: element references are missing")
            else:
                try:
                    validate_fal_video_elements(elements, prompt)
                except Exception as exc:
                    errors.append(f"shot {shot_id}: elements do not validate ({type(exc).__name__})")
        elif elements not in (None, []):
            errors.append(f"shot {shot_id}: unpriced elements are present while uses_elements is false")
        rate = Decimal(str(kling_3_pro_rate_usd_per_second(
            generate_audio=audio, with_elements=elements_flag)))
        cost = (Decimal(int(duration)) * rate).quantize(Decimal("0.001"))
        rates.append(rate)
        costs.append(cost)
        retry_reserve += cost
        if generation.get("rate_usd_per_second") is None or Decimal(str(
                generation.get("rate_usd_per_second"))) != rate:
            errors.append(f"shot {shot_id}: rate_usd_per_second does not match the current provider/model tier")
        try:
            supplied_cost = _parse_money(
                generation.get("estimated_cost_usd"),
                f"shot {shot_id} estimated_cost_usd", [])
        except Exception:
            supplied_cost = None
        if supplied_cost is None or supplied_cost != cost:
            errors.append(f"shot {shot_id}: estimated_cost_usd does not match recalculated provider cost")
        if profile is not None:
            if (generation.get("expected_width") != profile["width"]
                    or generation.get("expected_height") != profile["height"]):
                errors.append(f"shot {shot_id}: expected output dimensions do not match output_profile")
        if not isinstance(generation.get("keyframe_file"), str) or not generation.get("keyframe_file"):
            errors.append(f"shot {shot_id}: keyframe_file is missing")
        if not isinstance(generation.get("keyframe_sha256"), str) or not re.fullmatch(
                r"[0-9a-f]{64}", generation.get("keyframe_sha256", "")):
            errors.append(f"shot {shot_id}: keyframe_sha256 is missing or malformed")
        expected_key = idempotency_key(
            project_id, shot_id, PROVIDER_ID, MODEL_ID,
            generation.get("keyframe_sha256"), prompt,
            duration_seconds=duration, generate_audio=audio,
            elements=elements, output_profile=profile,
            rate_usd_per_second=rate,
            request_options=generation.get("provider_request_options"))
        if generation.get("idempotency_key") != expected_key:
            errors.append(f"shot {shot_id}: idempotency_key does not match the effective request identity")

    total_seconds = sum(durations)
    total_cost = sum(costs, Decimal("0")).quantize(Decimal("0.001"))
    retry_budget = retry_reserve.quantize(Decimal("0.001"))
    worst_case = (total_cost + retry_budget).quantize(Decimal("0.001"))
    planned_attempts = 2 * len(generations)
    plan_metrics = {
        "total_seconds": total_seconds,
        "estimated_cost_usd": total_cost,
        "retry_reserve_usd": retry_budget,
        "worst_case_cost_usd": worst_case,
        "planned_billable_attempts": planned_attempts,
    }
    for name, expected in plan_metrics.items():
        try:
            if name in ("estimated_cost_usd", "retry_reserve_usd", "worst_case_cost_usd"):
                actual = _parse_money(plan.get(name), f"plan {name}", [])
                expected_value = expected
            elif name == "total_seconds":
                actual = Decimal(str(plan.get(name)))
                expected_value = Decimal(expected)
            else:
                actual = int(plan.get(name))
                expected_value = expected
            if actual != expected_value:
                errors.append(f"plan {name} does not match recomputed value")
        except Exception:
            errors.append(f"plan {name} is missing or malformed")

    scope = plan.get("scope_asset_ids")
    if not isinstance(scope, list) or any(
            not isinstance(x, str) or not x for x in scope):
        errors.append("execution plan scope_asset_ids must be a list of non-empty asset ids")
        scope = []
    elif scope != sorted(set(scope)):
        errors.append("execution plan scope_asset_ids must be sorted and unique")

    if not errors:
        try:
            recomputed = compute_plan_hash(
                project_id, plan["provider_id"], plan["model"],
                plan["operation"], generations,
                output_profile=profile, scope_asset_ids=scope)
            if plan.get("plan_hash") != recomputed:
                errors.append("execution plan hash mismatch: effective request or material plan fields changed after authorization")
        except Exception as exc:
            errors.append(f"execution plan hash could not be recomputed ({type(exc).__name__})")

    fingerprint = compute_authorization_fingerprint(authorization)
    if not fingerprint:
        errors.append("independent authorization record is missing")
    elif plan.get("authorization_fingerprint") != fingerprint:
        errors.append("independent authorization record does not match the approval snapshot bound to this plan")

    if not errors:
        auth_errors = validate_authorization(
            authorization, provider_id=plan["provider_id"],
            model=plan["model"], operation=plan["operation"],
            required_generations=len(generations),
            scope_asset_ids=scope,
            plan_hash=plan["plan_hash"],
            planned_total_cost_usd=total_cost,
            retry_reserve_usd=retry_budget,
            planned_generated_seconds=total_seconds,
            planned_billable_attempts=planned_attempts)
        errors.extend(f"authorization: {item}" for item in auth_errors)
    limits = {}
    if isinstance(authorization, dict):
        limits = {
            "max_total_spend_usd": authorization.get("max_total_spend_usd"),
            "max_retry_spend_usd": authorization.get("max_retry_spend_usd"),
            "max_generated_seconds": authorization.get("max_generated_seconds"),
            "max_billable_attempts": authorization.get("max_billable_attempts"),
        }
        copied = {
            "authorized_max_total_spend_usd": _authorization_money(authorization, "max_total_spend_usd"),
            "authorized_max_retry_spend_usd": _authorization_money(authorization, "max_retry_spend_usd"),
            "authorized_max_generated_seconds": _authorization_number(authorization, "max_generated_seconds"),
            "authorized_max_billable_attempts": _authorization_number(authorization, "max_billable_attempts"),
        }
        for key, expected in copied.items():
            if plan.get(key) != expected:
                errors.append(f"plan field {key} does not match independent authorization")
    return errors, plan_metrics, limits, [g.get("idempotency_key") for g in generations if isinstance(g, dict)]


def _fail(message, code="validation-failed"):
    raise ImageToVideoError(message, code=code)


# ------------------------------------------------------------------
# Text-overlay prohibition
# ------------------------------------------------------------------

def validate_text_overlay_policy(policy) -> list:
    """Text-overlay policy errors (empty list = valid).

    The policy must be an object carrying all six flags, each
    exactly False. A missing flag, a True flag, or a non-boolean
    value is an error naming the flag — nothing is silently
    treated as disabled.
    """
    errors: list[str] = []
    if not isinstance(policy, dict):
        return ["text overlay policy must be an object"]
    for flag in TEXT_OVERLAY_FLAGS:
        if flag not in policy:
            errors.append(
                f"text overlay policy is missing {flag!r}: every "
                "overlay flag must be explicitly False")
        elif policy[flag] is not False:
            errors.append(
                f"text overlay {flag!r} is not False: on-screen "
                "text is prohibited for this production")
    for key in policy:
        if key not in TEXT_OVERLAY_FLAGS:
            errors.append(
                f"text overlay policy carries unknown flag {key!r}")
    return errors


# ------------------------------------------------------------------
# Motion prompts
# ------------------------------------------------------------------

def validate_motion_prompt(motion) -> list:
    """Motion-prompt structure errors (empty list = valid).

    Every field must be a non-empty string. A prompt with only
    camera movement (all non-camera fields empty or missing) is
    rejected as camera-only: camera movement alone is never a
    subject motion.
    """
    errors: list[str] = []
    if not isinstance(motion, dict):
        return ["motion prompt must be an object with "
                + ", ".join(MOTION_PROMPT_FIELDS)]
    for field in MOTION_PROMPT_FIELDS:
        value = motion.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(
                f"motion prompt field {field!r} is missing or "
                "empty: subject, face, body, hand/prop, "
                "hair/cloth, environment and camera movement "
                "must each be specified")
    non_camera = [f for f in MOTION_PROMPT_FIELDS if f != "camera"]
    if not any(isinstance(motion.get(f), str)
               and motion.get(f).strip() for f in non_camera):
        errors.append(
            "motion prompt is camera-only: no subject, face, "
            "body, hand/prop, hair/cloth or environment movement "
            "is specified — camera movement alone is never "
            "image-to-video motion")
    return errors


def build_i2v_motion_prompt(motion) -> str:
    """Compose the provider motion prompt from its structure.

    Fields are joined in MOTION_PROMPT_FIELDS order, then the
    text-prohibition clause is appended. The result must fit
    the provider's 2500-character prompt limit.
    """
    errors = validate_motion_prompt(motion)
    if errors:
        raise ImageToVideoError(
            ["motion prompt:"] + errors, code="validation-failed")
    text = "; ".join(motion[field].strip()
                      for field in MOTION_PROMPT_FIELDS)
    text = f"{text}. {TEXT_PROHIBITION_CLAUSE}"
    if len(text) > MOTION_PROMPT_MAX_CHARS:
        _fail("motion prompt is "
              f"{len(text)} characters, over the provider limit "
              f"of {MOTION_PROMPT_MAX_CHARS}",
              code="validation-failed")
    return text


# ------------------------------------------------------------------
# Source images
# ------------------------------------------------------------------

def validate_output_profile(profile) -> dict:
    """Validate an output-profile record; return its normalized
    form (``aspect_ratio``, ``width``, ``height``, ``aspect``).

    The record must carry a positive integer ``width`` and
    ``height``. When it also carries ``aspect_ratio`` (``"W:H"``)
    that ratio must equal the reduced width:height exactly —
    a record claiming 9:16 for 1920x1080 dimensions is
    rejected. When ``aspect_ratio`` is absent it is derived
    from the dimensions. Extra keys (audio, codec, frame rate)
    are ignored: this validates the geometry only. A
    non-object record, a missing or non-positive dimension,
    or a malformed / inconsistent aspect ratio raises.
    """
    if not isinstance(profile, dict):
        _fail("output profile must be an object with "
              "aspect_ratio, width and height",
              code="validation-failed")
    width = profile.get("width")
    height = profile.get("height")
    for name, value in (("width", width), ("height", height)):
        if not isinstance(value, int) or isinstance(value, bool) \
                or value <= 0:
            _fail(f"output profile {name} is {value!r}: it must "
                  "be a positive integer",
                  code="validation-failed")
    divisor = math.gcd(width, height)
    reduced = f"{width // divisor}:{height // divisor}"
    aspect_ratio = profile.get("aspect_ratio")
    if aspect_ratio is None:
        aspect_ratio = reduced
    elif not isinstance(aspect_ratio, str):
        _fail(f"output profile aspect_ratio is "
              f"{aspect_ratio!r}: it must be a \"W:H\" string",
              code="validation-failed")
    else:
        parts = aspect_ratio.split(":")
        if len(parts) != 2:
            _fail(f"output profile aspect_ratio "
                  f"{aspect_ratio!r} is not a \"W:H\" ratio",
                  code="validation-failed")
        try:
            num, den = int(parts[0]), int(parts[1])
        except ValueError:
            _fail(f"output profile aspect_ratio "
                  f"{aspect_ratio!r} is not a \"W:H\" ratio",
                  code="validation-failed")
        if num <= 0 or den <= 0:
            _fail(f"output profile aspect_ratio "
                  f"{aspect_ratio!r} must have positive parts",
                  code="validation-failed")
        reduced_parts = reduced.split(":")
        if (num, den) != (int(reduced_parts[0]),
                          int(reduced_parts[1])):
            _fail(f"output profile aspect_ratio "
                  f"{aspect_ratio!r} does not match its "
                  f"dimensions {width}x{height} "
                  f"(reduced {reduced})",
                  code="validation-failed")
        aspect_ratio = reduced
    return {"aspect_ratio": aspect_ratio, "width": width,
            "height": height, "aspect": width / height}


def validate_shot_duration(duration) -> list:
    """Per-shot duration errors (empty list = valid).

    The duration must be a whole number of seconds inside the
    provider duration enum (3-15 s). A missing duration, a
    non-numeric value, a fractional second, or a value outside
    the enum is an error — never silently replaced by a global
    duration and never silently transformed.
    """
    if isinstance(duration, bool) \
            or not isinstance(duration, (int, float)):
        return ["shot duration is missing or not a number: every "
                "shot must carry its own visual.duration_seconds"]
    if isinstance(duration, float) and not duration.is_integer():
        return [f"shot duration {duration!r} is not a whole "
                "number of seconds: the provider duration enum "
                "is whole seconds only"]
    value = int(duration)
    if value < PROVIDER_DURATION_MIN_SECONDS \
            or value > PROVIDER_DURATION_MAX_SECONDS:
        return [f"shot duration {value}s is outside the provider "
                f"duration enum "
                f"{PROVIDER_DURATION_MIN_SECONDS}-"
                f"{PROVIDER_DURATION_MAX_SECONDS}s"]
    return []


def validate_source_image(path, *, expected_sha256=None,
                          max_bytes=START_IMAGE_MAX_BYTES,
                          output_profile=None,
                          ffprobe="ffprobe") -> dict:
    """Validate a verified source keyframe.

    The file must exist, fit the provider's start-image size
    limit, match the expected SHA-256 when one is given, and
    probe as an image of a supported codec at or above the
    provider's minimum pixels. Returns the measured record
    (path, sha256, bytes, codec, width, height, aspect ratio).

    When ``output_profile`` is given (a record validated by
    :func:`validate_output_profile`, or a raw record — it is
    validated here), the image must additionally conform to
    that profile BEFORE any provider submission: its aspect
    ratio must be within
    ``OUTPUT_PROFILE_ASPECT_TOLERANCE`` of the profile aspect
    and its dimensions must be at or above the provider
    minimum (the profile width/height are the EXPECTED OUTPUT
    dimensions, not a minimum input size — a smaller image in
    the right ratio, e.g. 540x960 for a 1080x1920 profile,
    passes). A non-conforming image raises: it is never
    silently stretched, cropped or otherwise converted to fit
    (no auto-conversion is implemented). When no
    output_profile is supplied the legacy generic provider
    aspect range (0.40-2.50) applies; the execution-plan path
    always supplies one.
    """
    if not isinstance(path, str) or not path:
        _fail("source image path is missing",
              code="validation-failed")
    if not os.path.isfile(path):
        _fail(f"source image {path!r} does not exist",
              code="validation-failed")
    size = os.path.getsize(path)
    if size > max_bytes:
        _fail(f"source image {path!r} is {size} bytes, over the "
              f"provider start-image limit of {max_bytes}",
              code="validation-failed")
    with open(path, "rb") as handle:
        raw = handle.read()
    sha256 = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and sha256 != expected_sha256:
        _fail(f"source image {path!r} sha256 mismatch: expected "
              f"{expected_sha256[:16]}..., measured "
              f"{sha256[:16]}...",
              code="validation-failed")
    probe = pa.probe_media_file(path, ffprobe=ffprobe)
    codec = probe.get("video_codec")
    if codec not in START_IMAGE_CODECS:
        _fail(f"source image {path!r} probed as codec "
              f"{codec!r}: not a supported start-image codec "
              f"({', '.join(sorted(START_IMAGE_CODECS))})",
              code="validation-failed")
    width = probe.get("width")
    height = probe.get("height")
    if not isinstance(width, int) or not isinstance(height, int) \
            or width < START_IMAGE_MIN_PIXELS \
            or height < START_IMAGE_MIN_PIXELS:
        _fail(f"source image {path!r} is {width}x{height}: "
              "below the provider minimum of "
              f"{START_IMAGE_MIN_PIXELS}x{START_IMAGE_MIN_PIXELS}",
              code="validation-failed")
    aspect = width / height
    normalized_profile = None
    if output_profile is not None:
        normalized_profile = validate_output_profile(
            output_profile)
        if abs(aspect - normalized_profile["aspect"]) \
                > OUTPUT_PROFILE_ASPECT_TOLERANCE:
            _fail(f"source image {path!r} aspect ratio "
                  f"{aspect:.4f} does not conform to the output "
                  f"profile {normalized_profile['aspect_ratio']} "
                  f"(aspect "
                  f"{normalized_profile['aspect']:.4f}, "
                  "tolerance "
                  f"{OUTPUT_PROFILE_ASPECT_TOLERANCE}): "
                  "a non-conforming keyframe blocks submission "
                  "— it is never stretched or converted to fit",
                  code="validation-failed")
    elif aspect < 0.40 or aspect > 2.50:
        _fail(f"source image {path!r} aspect ratio "
              f"{aspect:.3f} is outside the provider range "
              "0.40-2.50",
              code="validation-failed")
    divisor = math.gcd(width, height)
    record = {"path": path, "sha256": sha256, "bytes": size,
              "codec": codec, "mime": START_IMAGE_CODECS[codec],
              "width": width, "height": height,
              "aspect_ratio": f"{width // divisor}:"
                              f"{height // divisor}"}
    if normalized_profile is not None:
        record["output_profile"] = normalized_profile
        record["expected_width"] = normalized_profile["width"]
        record["expected_height"] = normalized_profile["height"]
    return record


def keyframe_data_uri(validated_image) -> str:
    """A validated keyframe as a base64 data URI (fal.ai input).

    Only a keyframe validated by :func:`validate_source_image`
    may be transmitted; the data URI is built from the file on
    disk, never from an unvalidated path.
    """
    if not isinstance(validated_image, dict) \
            or not validated_image.get("path"):
        _fail("keyframe data URI needs a validated image record",
              code="validation-failed")
    with open(validated_image["path"], "rb") as handle:
        encoded = base64.b64encode(handle.read()).decode("ascii")
    return (f"data:{validated_image['mime']};base64,{encoded}")


# ------------------------------------------------------------------
# Identity references and elements conditioning
# (CF-WO-P1-006-R2-PREFLIGHT)
#
# Roles, kept separate by design:
# - the keyframe (start_image_url) is the COMPOSITION / scene
#   context for one shot: where the character is, what the
#   scene looks like, the framing.
# - an elements entry is IDENTITY PRESERVATION for one
#   recurring character: the approved frontal view plus 1-3
#   additional angle references, the same references on every
#   shot containing that character. The prompt references them
#   as @Element1, @Element2, ... in prompt-reference order.
# A shot without the recurring character gets NO elements
# entry — never an unrelated reference. A missing or pending
# reference BLOCKS the plan; a different reference is never
# silently substituted. No identity preservation is claimed to
# be perfect: elements conditioning is a provider input, and
# whether the generated frames kept the identity is decided
# afterwards by human review (see record_character_drift_review).
# ------------------------------------------------------------------

# Reference-asset status values. Only "approved" may be
# transmitted; "pending-generation-after-script-approval" (and
# any other value) blocks the plan.
REFERENCE_STATUS_APPROVED = "approved"
REFERENCE_STATUS_PENDING = "pending-generation-after-script-approval"
ELEMENT_MIN_REFERENCES = 1
ELEMENT_MAX_REFERENCES = 3


def _reference_file_path(record, workspace_root):
    """Resolve a reference record's path (workspace-relative or
    absolute) to a real filesystem path, or None."""
    path = (record or {}).get("path")
    if not isinstance(path, str) or not path:
        return None
    if os.path.isabs(path):
        return path
    if workspace_root:
        return os.path.join(workspace_root, path)
    return path


def validate_reference_asset(record, *, workspace_root=None) -> list:
    """Reference-asset validation errors (empty list = valid).

    The record must name an asset id, point at a file that
    exists, fit the provider's image size limit, match its
    recorded SHA-256, decode as a supported image at or above
    the provider minimum with known dimensions, be approved at
    project level, and carry a recorded transmission permission.
    A missing file, a hash mismatch, an undecodable file, a
    pending approval, or a missing transmission permission is
    an error — never a silent substitution.
    """
    errors: list[str] = []
    if not isinstance(record, dict):
        return ["identity reference must be an object"]
    asset_id = record.get("asset_id")
    if not isinstance(asset_id, str) or not asset_id:
        errors.append("identity reference has no asset_id")
    path = _reference_file_path(record, workspace_root)
    if path is None:
        errors.append(
            f"identity reference {asset_id!r} has no path")
        return errors
    if not os.path.isfile(path):
        errors.append(
            f"identity reference {asset_id!r} file {path!r} "
            "does not exist: a missing reference blocks "
            "submission — it is never silently substituted")
        return errors
    expected_sha256 = record.get("sha256")
    try:
        info = validate_source_image(
            path, expected_sha256=expected_sha256)
    except ImageToVideoError as exc:
        errors.append(
            f"identity reference {asset_id!r}: {exc}")
        return errors
    mime = record.get("mime")
    if mime is not None and mime != info["mime"]:
        errors.append(
            f"identity reference {asset_id!r} mime "
            f"{mime!r} does not match the decoded image mime "
            f"{info['mime']!r}")
    if record.get("status") != REFERENCE_STATUS_APPROVED:
        errors.append(
            f"identity reference {asset_id!r} is not approved "
            f"(status {record.get('status')!r}): a pending or "
            "missing reference is a BLOCKED plan, not a "
            "skipped element")
    if record.get("transmission_permitted") is not True:
        errors.append(
            f"identity reference {asset_id!r} has no recorded "
            "transmission permission: transmission permission "
            "must be recorded before the reference is sent")
    return errors


def validate_identity_binding(binding, *, workspace_root=None) -> list:
    """Identity-binding errors (empty list = valid).

    One binding is one character's elements entry: a frontal
    reference plus 1-3 additional angle references, all
    validated by :func:`validate_reference_asset`. A binding
    carrying a ``video_url`` or a ``voice_id`` is an error:
    this production uses image elements only, and no voice is
    bound to an element (generation runs with generate_audio
    false).
    """
    errors: list[str] = []
    if not isinstance(binding, dict):
        return ["identity binding must be an object"]
    character_id = binding.get("character_id")
    if not isinstance(character_id, str) or not character_id:
        errors.append("identity binding has no character_id")
    if binding.get("video_url") is not None:
        errors.append(
            "identity binding carries video_url: this "
            "production uses image elements only")
    if binding.get("voice_id") is not None:
        errors.append(
            "identity binding carries voice_id: no voice is "
            "bound to an element (generate_audio is false)")
    frontal = binding.get("frontal")
    if frontal is None:
        errors.append(
            "identity binding has no frontal reference: the "
            "main frontal view is required")
    else:
        errors += [f"frontal: {err}" for err in
                   validate_reference_asset(
                       frontal, workspace_root=workspace_root)]
    additional = binding.get("additional")
    if not isinstance(additional, list):
        errors.append(
            "identity binding needs 'additional': a list of "
            "1-3 additional angle references")
    else:
        if len(additional) < ELEMENT_MIN_REFERENCES:
            errors.append(
                "identity binding needs at least "
                f"{ELEMENT_MIN_REFERENCES} additional reference "
                "image: additional angles are required")
        if len(additional) > ELEMENT_MAX_REFERENCES:
            errors.append(
                "identity binding carries "
                f"{len(additional)} additional reference images: "
                f"at most {ELEMENT_MAX_REFERENCES} are supported")
        for position, ref in enumerate(additional, start=1):
            errors += [f"additional[{position}]: {err}" for err in
                       validate_reference_asset(
                           ref, workspace_root=workspace_root)]
    return errors


def build_elements_payload(bindings, *, workspace_root=None) -> list:
    """Build the provider ``elements`` array from identity bindings.

    ``bindings`` is a list of identity bindings, one per
    character, in prompt-reference order (element 1 is
    ``@Element1``). Every binding is validated first; an
    invalid, pending or missing reference raises instead of
    producing a partial array. Each element carries the frontal
    image URL and the 1-3 additional reference image URLs as
    base64 data URIs built from the validated local files (the
    same mechanism as the keyframe data URI). The keyframe /
    start image is NOT part of this array: it stays separate as
    ``start_image_url``.

    Transmission contract (resolution (i), established
    2026-11-28 from the official fal.ai API page for
    fal-ai/kling-video/v3/pro/image-to-video,
    https://fal.ai/models/fal-ai/kling-video/v3/pro/
    image-to-video/api, Files section): "Some attributes in
    the API accept file URLs as input. Whenever that's the case
    you can pass your own URL or a Base64 data URI." The
    element image fields (``frontal_image_url``,
    ``reference_image_urls``) are file-URL attributes of this
    endpoint, so base64 data URIs ARE a supported
    representation — the earlier report wording "as URLs" was
    wrong for elements and is corrected in the runtime doc
    (the authorization sheet wording is corrected separately).
    The references are sent as data URIs in the request body;
    they are NOT uploaded to a CDN first. No payload content
    ever appears in an error message on this path: failures
    name the asset id, the local path, or a SHA-256 prefix
    only — never a data URI or base64 blob.
    """
    if not isinstance(bindings, list) or not bindings:
        _fail("elements payload needs a non-empty list of "
              "identity bindings: one per character, in "
              "prompt-reference order",
              code="validation-failed")
    payload = []
    for binding in bindings:
        errors = validate_identity_binding(
            binding, workspace_root=workspace_root)
        if errors:
            raise ImageToVideoError(
                ["identity binding invalid:"] + errors,
                code="validation-failed")
        frontal = validate_source_image(
            _reference_file_path(binding["frontal"], workspace_root),
            expected_sha256=binding["frontal"].get("sha256"))
        frontal_url = keyframe_data_uri(frontal)
        reference_urls = []
        for ref in binding["additional"]:
            info = validate_source_image(
                _reference_file_path(ref, workspace_root),
                expected_sha256=ref.get("sha256"))
            reference_urls.append(keyframe_data_uri(info))
        payload.append(
            {"frontal_image_url": frontal_url,
             "reference_image_urls": reference_urls})
    return payload


def build_shot_elements(shot, identity_bindings, *,
                        workspace_root=None):
    """The ``elements`` array for one shot, or None.

    ``identity_bindings`` maps shot_id to a list of identity
    bindings for that shot (or None when the production carries
    no identity bindings at all — the legacy path, unchanged).
    A shot with no ``character_id`` gets NO elements entry. A
    shot with a character but no binding for it raises: a
    missing reference blocks submission, it is never silently
    substituted or skipped.
    """
    if identity_bindings is None:
        return None
    if not isinstance(shot, dict):
        _fail("shot elements need a shot object",
              code="validation-failed")
    if not shot.get("character_id"):
        return None
    shot_id = shot.get("shot_id") or "unknown-shot"
    bindings = identity_bindings.get(shot_id)
    if bindings is None:
        _fail(f"shot {shot_id}: character "
              f"{shot.get('character_id')!r} has no identity "
              "binding — a missing character reference blocks "
              "submission",
              code="validation-failed")
    return build_elements_payload(
        bindings, workspace_root=workspace_root)


def retention_truth_table() -> list:
    """The retention / ACL / ZDR truth table for this endpoint.

    Delegates to the provider contract (the single source of
    truth); see ``runtime.provider_contracts``.
    """
    return fal_retention_truth_table()


# ------------------------------------------------------------------
# Authorization gate
# ------------------------------------------------------------------

def validate_authorization(authorization, *, provider_id,
                           model, operation, required_generations,
                           scope_asset_ids,
                           plan_hash=_MISSING,
                           planned_total_cost_usd=_MISSING,
                           retry_reserve_usd=_MISSING,
                           planned_generated_seconds=_MISSING,
                           planned_billable_attempts=_MISSING) -> list:
    """Authorization-record errors (empty list = authorized).

    The record must name who authorized it, the exact provider /
    model / operation, a generation budget covering the required
    generations, and a scope containing every asset id that will
    be transmitted. An expired record is refused. A missing
    record is refused — there is no implicit authorization.

    Monetary limits are mandatory record fields, enforced here
    with exact decimal arithmetic — report text or a displayed
    cost estimate is never authorization:

    * ``max_total_spend_usd`` — the authorized initial planned
      cost; the planned initial cost must not exceed it.
    * ``max_retry_spend_usd`` — the authorized retry reserve;
      the retry reserve (one retry per shot, the approved
      one-retry-per-shot policy) must not exceed it. The worst
      case is initial cost + retry reserve.
    * ``max_generated_seconds`` — the authorized initial
      generated seconds; the planned generated seconds must
      not exceed it (retry seconds are bounded by the retry
      spend, since cost is per second).
    * ``max_billable_attempts`` — the authorized billable
      attempts INCLUDING retries; the planned billable attempt
      count (initial generations plus one retry slot per
      generation) must not exceed it.
    * ``plan_hash`` — the SHA-256 identity of the exact plan
      this authorization approved; it must match the expected
      hash supplied as the ``plan_hash`` keyword argument.

    The planned values (``planned_total_cost_usd``,
    ``retry_reserve_usd``, ``planned_generated_seconds``,
    ``planned_billable_attempts``) and the expected
    ``plan_hash`` are REQUIRED keyword arguments with no
    default: omitting one is an error, never a silent pass.
    Missing, malformed, NaN/infinite or negative limits are
    errors, checked BEFORE any provider submission.
    """
    errors: list[str] = []
    if not isinstance(authorization, dict):
        return ["image-to-video authorization is missing: no paid "
                "submission without an explicit authorization "
                "record"]
    authorized_by = authorization.get("authorized_by")
    if not isinstance(authorized_by, str) or not authorized_by:
        errors.append("authorization record has no authorized_by")
    if authorization.get("provider_id") != provider_id:
        errors.append(
            "authorization provider "
            f"{authorization.get('provider_id')!r} does not match "
            f"the required provider {provider_id!r}")
    if authorization.get("model") != model:
        errors.append(
            f"authorization model {authorization.get('model')!r} "
            f"does not match the required model {model!r}")
    if authorization.get("operation") != operation:
        errors.append(
            "authorization operation "
            f"{authorization.get('operation')!r} does not match "
            f"the required operation {operation!r}")
    budget = authorization.get("max_generations")
    if not isinstance(budget, int) or isinstance(budget, bool) \
            or budget < required_generations:
        errors.append(
            "authorization generation budget "
            f"{budget!r} does not cover the required "
            f"{required_generations} generations")
    scope = authorization.get("scope")
    if not isinstance(scope, list):
        errors.append("authorization scope must be a list of "
                      "asset ids")
    else:
        missing = [asset for asset in (scope_asset_ids or [])
                   if asset not in scope]
        if missing:
            errors.append(
                "authorization scope does not cover transmitted "
                f"assets: {', '.join(sorted(missing))}")
    expires_at = authorization.get("expires_at")
    if expires_at is not None:
        try:
            text = str(expires_at)
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            expiry = datetime.fromisoformat(text)
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            if expiry <= datetime.now(timezone.utc):
                errors.append(
                    "authorization record expired at "
                    f"{authorization.get('expires_at')!r}")
        except ValueError:
            errors.append(
                "authorization expires_at "
                f"{expires_at!r} is not an ISO timestamp")
    # ---- mandatory monetary limits (authorization record) ----
    max_total = _parse_money(
        authorization.get("max_total_spend_usd"),
        "authorization max_total_spend_usd", errors)
    max_retry = _parse_money(
        authorization.get("max_retry_spend_usd"),
        "authorization max_retry_spend_usd", errors)
    max_seconds = _parse_nonneg_number(
        authorization.get("max_generated_seconds"),
        "authorization max_generated_seconds", errors)
    max_attempts = _parse_nonneg_int(
        authorization.get("max_billable_attempts"),
        "authorization max_billable_attempts", errors)
    auth_hash = authorization.get("plan_hash")
    if not isinstance(auth_hash, str) \
            or not re.fullmatch(r"[0-9a-f]{64}", auth_hash):
        errors.append(
            "authorization plan_hash is missing or not a "
            "64-character lowercase hex SHA-256 digest: an "
            "authorization must name the exact execution plan "
            "it approved")
    # ---- planned values (required keyword arguments) ---------
    if planned_total_cost_usd is _MISSING:
        errors.append(
            "validate_authorization needs planned_total_cost_usd: "
            "the planned initial cost must be supplied — it is "
            "never assumed")
        planned_total = None
    else:
        planned_total = _parse_money(
            planned_total_cost_usd,
            "planned total cost (planned_total_cost_usd)", errors)
    if retry_reserve_usd is _MISSING:
        errors.append(
            "validate_authorization needs retry_reserve_usd: the "
            "retry reserve (one retry per shot) must be "
            "supplied — it is never assumed")
        reserve = None
    else:
        reserve = _parse_money(
            retry_reserve_usd,
            "retry reserve (retry_reserve_usd)", errors)
    if planned_generated_seconds is _MISSING:
        errors.append(
            "validate_authorization needs "
            "planned_generated_seconds: the planned generated "
            "seconds must be supplied — they are never assumed")
        planned_seconds = None
    else:
        planned_seconds = _parse_nonneg_number(
            planned_generated_seconds,
            "planned generated seconds "
            "(planned_generated_seconds)", errors)
    if planned_billable_attempts is _MISSING:
        errors.append(
            "validate_authorization needs "
            "planned_billable_attempts: the planned billable "
            "attempt count (including retry slots) must be "
            "supplied — it is never assumed")
        planned_attempts = None
    else:
        planned_attempts = _parse_nonneg_int(
            planned_billable_attempts,
            "planned billable attempts "
            "(planned_billable_attempts)", errors)
    if plan_hash is _MISSING:
        errors.append(
            "validate_authorization needs plan_hash: the "
            "expected execution-plan hash must be supplied — "
            "an authorization is never reused without proving "
            "it matches the plan")
        expected_hash = None
    elif not isinstance(plan_hash, str) \
            or not re.fullmatch(r"[0-9a-f]{64}", plan_hash):
        errors.append(
            "plan_hash (expected) is not a 64-character "
            "lowercase hex SHA-256 digest")
        expected_hash = None
    else:
        expected_hash = plan_hash
    if isinstance(auth_hash, str) and expected_hash is not None \
            and auth_hash != expected_hash:
        errors.append(
            "authorization plan_hash does not match the "
            "execution plan: the authorization was issued for "
            "a different plan — re-authorize the changed plan "
            "before submitting")
    # ---- enforce the limits against the plan -----------------
    if max_total is not None and planned_total is not None \
            and planned_total > max_total:
        errors.append(
            "planned initial cost "
            f"${planned_total} exceeds the authorized total "
            f"spend ${max_total}")
    if max_retry is not None and reserve is not None \
            and reserve > max_retry:
        errors.append(
            "retry reserve "
            f"${reserve} exceeds the authorized retry spend "
            f"${max_retry}")
    if max_seconds is not None and planned_seconds is not None \
            and planned_seconds > max_seconds:
        errors.append(
            "planned generated seconds "
            f"{planned_seconds} exceed the authorized maximum "
            f"{max_seconds}")
    if max_attempts is not None and planned_attempts is not None \
            and planned_attempts > max_attempts:
        errors.append(
            "planned billable attempts "
            f"{planned_attempts} (including retry slots) exceed "
            f"the authorized maximum {max_attempts}")
    return errors


def require_authorization(authorization, **kwargs):
    """Raise unless the authorization record is valid."""
    errors = validate_authorization(authorization, **kwargs)
    if errors:
        raise ImageToVideoError(
            ["image-to-video authorization denied:"] + errors,
            code="authorization-denied")


# ------------------------------------------------------------------
# Idempotency + uncertain-submission protection
# ------------------------------------------------------------------

def idempotency_key(project_id, shot_id, provider_id, model,
                    keyframe_sha256, prompt, *, duration_seconds=None,
                    generate_audio=None, elements=None,
                    output_profile=None, rate_usd_per_second=None,
                    request_options=None) -> str:
    """Deterministic identity for the entire effective shot request.

    The key changes when the keyframe, prompt, duration, audio setting,
    element-reference bytes/URLs, output geometry, provider rate tier or
    provider request options change. This prevents a newly authorised
    request from accidentally reusing the job from a different
    character-reference or pricing configuration.
    """
    if rate_usd_per_second is not None:
        try:
            rate_usd_per_second = format(
                Decimal(str(rate_usd_per_second)), "f")
        except Exception as exc:
            raise ValueError("rate_usd_per_second must be a finite decimal") from exc
    material = {
        "project_id": project_id, "shot_id": shot_id,
        "provider_id": provider_id, "model": model,
        "operation": OPERATION, "keyframe_sha256": keyframe_sha256,
        "prompt": prompt, "duration_seconds": duration_seconds,
        "generate_audio": generate_audio,
        "elements": _hash_material_value(elements),
        "output_profile": _hash_material_value(output_profile),
        "rate_usd_per_second": rate_usd_per_second,
        "request_options": _hash_material_value(request_options),
    }
    canonical = json.dumps(_hash_material_value(material), sort_keys=True,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class SubmissionLedger:
    """Idempotency ledger for I2V submissions (in-memory, with
    an optional JSON store file).

    A key is recorded on submission; a later call with the same
    key returns the recorded job id instead of resubmitting. A
    submission whose outcome is unknown is recorded as
    ``uncertain`` and NEVER auto-resubmitted — the operator must
    resolve it against the provider first.

    Attempt accounting (persistent, bounded): EVERY billable
    provider submission, including retries, is recorded as a
    separate attempt entry, and the counts survive process
    restarts because they live in the JSON store file — a new
    ``SubmissionLedger`` on the same store file reads the same
    attempts back. One key allows at most 2 attempts (the
    initial submission plus ONE retry, the approved
    one-retry-per-shot policy); a further attempt is refused
    by :func:`submit_i2v_generation` before any provider call.

    Attempt-record schema (per key, JSON-serializable)::

        {"job_id": <latest job id or None>,
         "status": <latest status>,
         "detail": <uncertain detail, when present>,
         "attempts": [{"attempt": 1, "job_id": ...,
                       "status": "submitted" | "done" | "failed"
                               | "uncertain",
                       "cost_usd": "1.344" | None,
                       "timestamp": "2026-11-28T...Z" | None},
                      ...],
         "attempt_count": <len(attempts)>,
         "total_cost_usd": "<decimal sum of known attempt costs>"
                          | None,
         "retry_cost_usd": "<decimal sum of known costs of "
                          "attempts after the first>" | "0" | None}

    Costs are stored as decimal strings (never binary floats)
    so retry-budget arithmetic stays exact. Legacy entries
    written before attempts existed (``{"job_id", "status"}``
    only) are migrated on load: a submitted/running/done/
    failed entry becomes one attempt, an uncertain entry
    keeps zero attempts. The top-level ``job_id``/``status``
    always describe the latest attempt, so existing lookups
    keep working.
    """

    def __init__(self, store_path=None):
        self.store_path = store_path
        self._entries: dict = {}
        self._thread_lock = threading.RLock()
        if store_path and os.path.isfile(store_path):
            self._reload_unlocked()

    @contextmanager
    def _store_lock(self):
        """Serialize persistent ledger transactions across processes."""
        if not self.store_path:
            with self._thread_lock:
                yield
            return
        parent = os.path.dirname(os.path.abspath(self.store_path))
        os.makedirs(parent, exist_ok=True)
        lock_path = self.store_path + ".lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        handle = os.fdopen(fd, "r+b", buffering=0)
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                if os.fstat(handle.fileno()).st_size == 0:
                    handle.write(b"0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()

    def _reload_unlocked(self):
        if not self.store_path or not os.path.isfile(self.store_path):
            self._entries = {}
            return
        try:
            with open(self.store_path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as exc:
            raise ImageToVideoError(
                [f"submission ledger cannot be safely read: {type(exc).__name__}"],
                code="ledger-integrity-failed") from exc
        if not isinstance(data, dict):
            raise ImageToVideoError(
                ["submission ledger root must be an object"],
                code="ledger-integrity-failed")
        self._entries = {
            key: self._normalize_entry(value)
            for key, value in data.items() if isinstance(value, dict)}

    @staticmethod
    def _normalize_entry(entry) -> dict:
        entry = dict(entry)
        attempts = entry.get("attempts")
        if not isinstance(attempts, list):
            attempts = []
            status = entry.get("status")
            job_id = entry.get("job_id")
            if isinstance(job_id, str) and job_id and status in (
                    "submitted", "running", "done", "failed"):
                attempts = [{"attempt": 1, "job_id": job_id,
                             "status": status, "cost_usd": None,
                             "timestamp": None}]
            entry["attempts"] = attempts
        cleaned = []
        for attempt in attempts:
            if not isinstance(attempt, dict):
                continue
            cleaned.append(dict(attempt))
        entry["attempts"] = cleaned
        for index, attempt in enumerate(cleaned, start=1):
            attempt.setdefault("attempt", index)
            attempt.setdefault("job_id", None)
            attempt.setdefault("status", entry.get("status"))
            attempt.setdefault("cost_usd", None)
            attempt.setdefault("timestamp", None)
        entry["attempt_count"] = len(cleaned)
        known_total = [cost for cost in
                       (_decimal_or_none(a.get("cost_usd"))
                        for a in cleaned) if cost is not None]
        entry["total_cost_usd"] = (
            str(sum(known_total, Decimal("0")))
            if known_total else None)
        retry_attempts = [a for a in cleaned
                          if isinstance(a.get("attempt"), int)
                          and a["attempt"] > 1]
        if not retry_attempts:
            entry["retry_cost_usd"] = "0"
        else:
            known_retry = [cost for cost in
                           (_decimal_or_none(a.get("cost_usd"))
                            for a in retry_attempts)
                           if cost is not None]
            entry["retry_cost_usd"] = (
                str(sum(known_retry, Decimal("0")))
                if known_retry else None)
        return entry

    def _save(self):
        if not self.store_path:
            return
        parent = os.path.dirname(os.path.abspath(self.store_path))
        os.makedirs(parent, exist_ok=True)
        fd, tmp = tempfile.mkstemp(
            prefix=os.path.basename(self.store_path) + ".",
            suffix=".tmp", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._entries, handle, indent=2,
                          sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.store_path)
            try:
                dir_fd = os.open(parent, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def lookup(self, key):
        """The ledger entry for a key, or None."""
        entry = self._entries.get(key)
        if not isinstance(entry, dict):
            return None
        copy = dict(entry)
        copy["attempts"] = [dict(a) for a in entry["attempts"]]
        return copy

    def is_uncertain(self, key) -> bool:
        entry = self.lookup(key)
        return bool(entry and entry.get("status") in
                    ("uncertain", "reserved"))

    def attempt_count(self, key) -> int:
        """Billable attempts recorded for a key (0 when none)."""
        entry = self._entries.get(key)
        if not isinstance(entry, dict):
            return 0
        return int(entry.get("attempt_count", 0))

    def attempts(self, key) -> list:
        """The per-attempt records for a key (copies)."""
        entry = self.lookup(key)
        return list(entry["attempts"]) if entry else []

    def retry_spend_usd(self, key=None) -> Decimal:
        """Known retry spend (attempts after the first).

        With ``key`` given, only that key's retries; without
        one, the total across every key in the ledger (the
        plan-wide retry budget). Unknown costs contribute
        nothing — a retry with an unknown cost is refused
        outright by the submit path instead.
        """
        total = Decimal("0")
        keys = [key] if key is not None else list(self._entries)
        for item in keys:
            entry = self._entries.get(item)
            if not isinstance(entry, dict):
                continue
            for attempt in entry.get("attempts") or []:
                if isinstance(attempt.get("attempt"), int) \
                        and attempt["attempt"] > 1:
                    cost = _decimal_or_none(
                        attempt.get("cost_usd"))
                    if cost is not None:
                        total += cost
        return total

    def total_spend_usd(self, key=None) -> Decimal:
        """Known total spend of recorded attempts."""
        total = Decimal("0")
        keys = [key] if key is not None else list(self._entries)
        for item in keys:
            entry = self._entries.get(item)
            if not isinstance(entry, dict):
                continue
            for attempt in entry.get("attempts") or []:
                cost = _decimal_or_none(attempt.get("cost_usd"))
                if cost is not None:
                    total += cost
        return total

    def reserve_attempt(self, key, cost_usd, *, plan_keys,
                        max_total_spend_usd, max_retry_spend_usd,
                        max_billable_attempts,
                        max_attempts_per_key=2):
        """Persistently reserve a billable attempt before provider I/O.

        The lock + reload + atomic replace make this transaction safe
        against concurrent ledger instances. A crash leaves ``reserved``
        in the ledger; that state is intentionally fail-closed and needs
        reconciliation rather than an automatic retry.
        """
        errors = []
        cost = _parse_money(cost_usd, "attempt_cost_usd", errors)
        max_total = _parse_money(max_total_spend_usd,
                                 "max_total_spend_usd", errors)
        max_retry = _parse_money(max_retry_spend_usd,
                                 "max_retry_spend_usd", errors)
        attempts_limit = _parse_nonneg_int(
            max_billable_attempts, "max_billable_attempts", errors)
        if errors or cost is None or max_total is None or max_retry is None:
            _fail("submission reservation has invalid authorization limits: "
                  + "; ".join(errors), code="authorization-denied")
        if not isinstance(plan_keys, list) or not plan_keys or any(
                not isinstance(item, str) or not item for item in plan_keys):
            _fail("submission reservation needs the complete plan key list",
                  code="authorization-denied")
        if len(set(plan_keys)) != len(plan_keys) or key not in plan_keys:
            _fail("submission reservation plan keys are duplicated or omit this shot",
                  code="authorization-denied")
        if not isinstance(max_attempts_per_key, int) or isinstance(
                max_attempts_per_key, bool) or max_attempts_per_key < 1:
            _fail("per-shot maximum attempts must be a positive integer",
                  code="validation-failed")

        with self._store_lock():
            if self.store_path:
                self._reload_unlocked()
            entry = self._entries.get(key)
            if isinstance(entry, dict):
                entry = self._normalize_entry(entry)
                self._entries[key] = entry
                if entry.get("status") in ("submitted", "running", "done"):
                    return {"reused": True, "job_id": entry.get("job_id"),
                            "attempt_number": entry.get("attempt_count", 1)}
                if entry.get("status") in ("uncertain", "reserved"):
                    _fail("submission is uncertain or already reserved; reconcile it before retrying",
                          code="submission-uncertain")

            attempt_number = self.attempt_count(key) + 1
            if attempt_number > max_attempts_per_key:
                _fail("per-shot billable attempt limit exhausted",
                      code="retry-limit-exceeded")

            total_attempts = 0
            initial_spend = Decimal("0")
            retry_spend = Decimal("0")
            for plan_key in plan_keys:
                saved = self._entries.get(plan_key)
                if not isinstance(saved, dict):
                    continue
                normalized = self._normalize_entry(saved)
                for saved_attempt in normalized.get("attempts") or []:
                    total_attempts += 1
                    prior_cost = _decimal_or_none(
                        saved_attempt.get("cost_usd"))
                    if prior_cost is None:
                        _fail("ledger contains an attempt with unknown cost; refusing further paid submissions",
                              code="ledger-integrity-failed")
                    if int(saved_attempt.get("attempt", 1)) > 1:
                        retry_spend += prior_cost
                    else:
                        initial_spend += prior_cost
            if total_attempts + 1 > attempts_limit:
                _fail("plan-wide billable attempt limit exhausted",
                      code="authorization-denied")
            if attempt_number == 1:
                if initial_spend + cost > max_total:
                    _fail("initial submission would exceed the authorized total-spend ceiling",
                          code="authorization-denied")
            elif retry_spend + cost > max_retry:
                _fail("retry would exceed the authorized retry-spend ceiling",
                      code="retry-budget-exceeded")

            attempts = [dict(item) for item in
                        ((entry or {}).get("attempts") or [])]
            attempts.append({
                "attempt": attempt_number, "job_id": None,
                "status": "reserved", "cost_usd": str(cost),
                "timestamp": _utc_now_iso()})
            new_entry = {"job_id": None, "status": "reserved",
                         "detail": "submission reserved before provider I/O",
                         "attempts": attempts}
            self._entries[key] = self._normalize_entry(new_entry)
            self._save()
            return {"reused": False, "job_id": None,
                    "attempt_number": attempt_number}

    def finalize_reserved_attempt(self, key, *, job_id, status,
                                  detail=None):
        """Finalize a persisted reservation without appending another attempt."""
        if status not in ("submitted", "running", "done", "failed", "uncertain"):
            _fail("reserved attempt final status is invalid",
                  code="validation-failed")
        with self._store_lock():
            if self.store_path:
                self._reload_unlocked()
            entry = self._entries.get(key)
            if not isinstance(entry, dict):
                _fail("cannot finalize a missing ledger reservation",
                      code="ledger-integrity-failed")
            entry = self._normalize_entry(entry)
            attempts = [dict(item) for item in entry.get("attempts", [])]
            if not attempts or attempts[-1].get("status") != "reserved":
                _fail("latest ledger attempt is not reserved",
                      code="ledger-integrity-failed")
            attempts[-1]["status"] = status
            attempts[-1]["job_id"] = job_id
            attempts[-1]["detail"] = str(detail)[:500] if detail else None
            entry["attempts"] = attempts
            entry["job_id"] = job_id
            entry["status"] = status
            entry["detail"] = str(detail)[:500] if detail else None
            self._entries[key] = self._normalize_entry(entry)
            self._save()
            return self.lookup(key)

    def record_attempt(self, key, job_id, status,
                       cost_usd=None):
        """Append one attempt record for a key and persist it.

        ``cost_usd`` is the billable cost of this attempt (a
        Decimal, number or numeric string; stored as a decimal
        string, or None when unknown). The top-level
        ``job_id``/``status`` follow the latest attempt.
        """
        entry = self._entries.get(key)
        if not isinstance(entry, dict):
            entry = {"job_id": None, "status": None,
                     "attempts": []}
        else:
            entry = self._normalize_entry(entry)
        cost = _decimal_or_none(cost_usd)
        entry["attempts"].append(
            {"attempt": len(entry["attempts"]) + 1,
             "job_id": job_id, "status": status,
             "cost_usd": str(cost) if cost is not None else None,
             "timestamp": _utc_now_iso()})
        entry["job_id"] = job_id
        entry["status"] = status
        entry = self._normalize_entry(entry)
        self._entries[key] = entry
        self._save()
        return self.lookup(key)

    def record_submission(self, key, job_id, status,
                          cost_usd=None):
        """Record one submission as an attempt (see
        :meth:`record_attempt`). Kept for existing callers:
        it appends an attempt instead of overwriting the
        entry, so earlier attempts are never lost.
        """
        return self.record_attempt(key, job_id, status,
                                   cost_usd=cost_usd)

    def record_uncertain(self, key, detail):
        prior = self._entries.get(key)
        attempts = []
        if isinstance(prior, dict):
            attempts = [dict(a) for a in
                        self._normalize_entry(prior)["attempts"]]
        attempts.append(
            {"attempt": len(attempts) + 1, "job_id": None,
             "status": "uncertain", "cost_usd": None,
             "timestamp": _utc_now_iso()})
        entry = {"job_id": None, "status": "uncertain",
                 "detail": str(detail)[:500], "attempts": attempts}
        self._entries[key] = self._normalize_entry(entry)
        self._save()
        return self.lookup(key)


# ------------------------------------------------------------------
# Request building + submission (through the provider contract)
# ------------------------------------------------------------------

def build_i2v_request(provider_id, model, *, prompt,
                      start_image_url, duration_seconds=6,
                      generate_audio=True, negative_prompt=None,
                      cfg_scale=None, elements=None,
                      lifecycle_expiration_seconds=None,
                      lifecycle_initial_acl=None) -> dict:
    """Build the provider I2V request via the provider contract.

    Preparation only: no submission, no charge. The packet
    carries the motion prompt as the canonical instruction; the
    contract validates every field for its own provider.
    ``elements`` (when given) is the validated provider
    ``elements`` array — one element per character, built by
    :func:`build_elements_payload`; the start image stays
    separate as ``start_image_url``. Retention overrides are
    passed through to the contract's retention headers.
    """
    contract = get_contract(provider_id)
    context = {"start_image_url": start_image_url,
               "duration": str(duration_seconds),
               "generate_audio": bool(generate_audio)}
    if negative_prompt is not None:
        context["negative_prompt"] = negative_prompt
    if cfg_scale is not None:
        context["cfg_scale"] = cfg_scale
    if elements is not None:
        context["elements"] = elements
    if lifecycle_expiration_seconds is not None:
        context["lifecycle_expiration_seconds"] = \
            lifecycle_expiration_seconds
    if lifecycle_initial_acl is not None:
        context["lifecycle_initial_acl"] = lifecycle_initial_acl
    return contract.build_request(
        {"canonical_instruction": prompt}, context, model)


def submit_i2v_generation(*args, **kwargs):
    """Refuse direct submissions; production must use the authorized executor.

    This guard exists so callers cannot submit a provider request by
    bypassing the independent authorization, complete-plan hash,
    output-profile check and persistent spend reservation performed by
    :func:`execute_i2v_plan`. The lower-level helper is intentionally
    private and only used by the executor; unit tests exercise it with
    mock adapters.
    """
    _fail(
        "direct I2V submission is disabled; build a fully authorized plan "
        "and call execute_i2v_plan with its independent authorization",
        code="authorization-denied")


def _submit_i2v_generation(adapter, request, context, *,
                          ledger, key, attempt_cost_usd=None,
                          max_retry_spend_usd=None,
                          max_attempts_per_key=2,
                          spend_limits=None) -> dict:
    """Submit one I2V generation, or reuse the recorded job.

    A key already in the ledger returns the recorded job id
    without calling the adapter — a retry never becomes a second
    paid submission. An uncertain key refuses outright. A
    submission whose outcome is unknown (the adapter reports
    ``submission-uncertain``) is recorded as uncertain and the
    error propagates — the caller must resolve it against the
    provider, never resubmit.

    Bounded retries: every billable submission, including
    retries, is recorded as a separate ledger attempt
    (``attempt_cost_usd`` is this attempt's billable cost).
    A call that would be the third attempt for a key — more
    than the initial submission plus ONE retry
    (``max_attempts_per_key``, default 2) — is refused with
    code ``retry-limit-exceeded`` before the adapter is
    called. A retry that would push the ledger's total retry
    spend over ``max_retry_spend_usd`` is refused with code
    ``retry-budget-exceeded``; a retry with an unknown cost
    under a retry budget is refused the same way, fail-closed.
    A first attempt is never a retry and is not charged
    against the retry budget. Retries are never automatic:
    the caller must call this function again explicitly, and
    an uncertain result is never retried here.
    """
    if not isinstance(max_attempts_per_key, int) \
            or isinstance(max_attempts_per_key, bool) \
            or max_attempts_per_key < 1:
        _fail("submit_i2v_generation needs max_attempts_per_key "
              "as an integer of at least 1",
              code="validation-failed")
    attempt_cost = None
    if attempt_cost_usd is not None:
        cost_errors: list[str] = []
        attempt_cost = _parse_money(
            attempt_cost_usd, "attempt_cost_usd", cost_errors)
        if cost_errors:
            _fail("; ".join(cost_errors), code="validation-failed")
    retry_budget = None
    if max_retry_spend_usd is not None:
        budget_errors: list[str] = []
        retry_budget = _parse_money(
            max_retry_spend_usd, "max_retry_spend_usd",
            budget_errors)
        if budget_errors:
            _fail("; ".join(budget_errors),
                  code="validation-failed")
    existing = ledger.lookup(key) if ledger is not None else None
    if existing and existing.get("job_id") \
            and existing.get("status") in (
                "submitted", "running", "done"):
        return {"job_id": existing["job_id"], "reused": True,
                "completed": existing.get("status") == "done",
                "output": None, "failure": None,
                "attempt_number": existing.get("attempt_count", 1)}
    if ledger is not None and ledger.is_uncertain(key):
        _fail("I2V submission key is recorded uncertain: resolve "
              "it against the provider before any further "
              "submission — never auto-resend",
              code="submission-uncertain")
    attempt_number = (ledger.attempt_count(key)
                      if ledger is not None else 0) + 1
    if attempt_number > max_attempts_per_key:
        _fail(f"I2V submission key has already used "
              f"{attempt_number - 1} attempts (limit "
              f"{max_attempts_per_key} attempts: the initial "
              "submission plus one retry): refusing further "
              "submission",
              code="retry-limit-exceeded")
    if attempt_number > 1 and retry_budget is not None:
        if attempt_cost is None:
            _fail("I2V retry needs a known attempt cost to "
                  "check against the retry budget: refusing a "
                  "retry with unknown cost",
                  code="retry-budget-exceeded")
        spent = ledger.retry_spend_usd() \
            if ledger is not None else Decimal("0")
        if spent + attempt_cost > retry_budget:
            _fail(f"I2V retry of ${attempt_cost} would bring "
                  f"retry spend to ${spent + attempt_cost}, over "
                  f"the authorized retry budget of "
                  f"${retry_budget}",
                  code="retry-budget-exceeded")
    reserved = False
    if spend_limits is not None:
        if ledger is None or not ledger.store_path:
            _fail("authorized spend enforcement requires a persistent on-disk ledger",
                  code="authorization-denied")
        if not isinstance(spend_limits, dict):
            _fail("spend_limits must be an authorization budget object",
                  code="authorization-denied")
        reservation = ledger.reserve_attempt(
            key, attempt_cost,
            plan_keys=spend_limits.get("plan_keys"),
            max_total_spend_usd=spend_limits.get(
                "max_total_spend_usd"),
            max_retry_spend_usd=spend_limits.get(
                "max_retry_spend_usd"),
            max_billable_attempts=spend_limits.get(
                "max_billable_attempts"),
            max_attempts_per_key=max_attempts_per_key)
        if reservation.get("reused"):
            return {"job_id": reservation.get("job_id"),
                    "reused": True,
                    "completed": False, "output": None,
                    "failure": None,
                    "attempt_number": reservation.get(
                        "attempt_number", attempt_number)}
        attempt_number = reservation["attempt_number"]
        reserved = True
    try:
        result = adapter.submit(request, context)
    except Exception as exc:  # noqa: BLE001 - classify + record
        code = getattr(exc, "code", "") or ""
        if reserved:
            ledger.finalize_reserved_attempt(
                key, job_id=None,
                status="uncertain" if code == "submission-uncertain"
                else "failed", detail=str(exc))
        elif code == "submission-uncertain":
            if ledger is not None:
                ledger.record_uncertain(key, str(exc))
        elif ledger is not None:
            ledger.record_attempt(key, None, "failed",
                                  cost_usd=attempt_cost)
        raise
    job_id = (result or {}).get("provider_job_id")
    if not isinstance(job_id, str) or not job_id:
        if reserved:
            ledger.finalize_reserved_attempt(
                key, job_id=None, status="uncertain",
                detail="adapter submit returned no provider job id")
        elif ledger is not None:
            ledger.record_uncertain(
                key, "adapter submit returned no provider job id")
        _fail("I2V submission returned no provider job id: "
              "recorded uncertain — resolve against the provider "
              "before any further submission",
              code="submission-uncertain")
    failure = (result or {}).get("failure")
    if failure is not None:
        message = failure.get("message") if isinstance(
            failure, dict) else str(failure)
        if reserved:
            ledger.finalize_reserved_attempt(
                key, job_id=job_id, status="failed", detail=message)
        elif ledger is not None:
            ledger.record_attempt(key, job_id, "failed",
                                  cost_usd=attempt_cost)
        _fail(f"I2V submission failed at the provider: {message}",
              code="provider-error")
    if reserved:
        status = "done" if result.get("completed") else "submitted"
        ledger.finalize_reserved_attempt(
            key, job_id=job_id, status=status)
    elif ledger is not None:
        status = "done" if result.get("completed") else "submitted"
        ledger.record_attempt(key, job_id, status,
                              cost_usd=attempt_cost)
    return {"job_id": job_id, "reused": False,
            "completed": bool(result.get("completed")),
            "output": result.get("output"), "failure": None,
            "attempt_number": attempt_number}


def poll_i2v_generation(adapter, job_id, context, *,
                        max_polls=60, poll_interval_s=5) -> dict:
    """Poll one I2V job until it completes or fails.

    Returns the adapter's terminal result (with the verified
    output artifact when completed). A failed job raises with
    code ``provider-error``; running out of polls raises with
    code ``poll-timeout`` and never claims completion.
    """
    if not isinstance(job_id, str) or not job_id:
        _fail("I2V poll needs a provider job id",
              code="validation-failed")
    last = None
    for _ in range(max(1, int(max_polls))):
        last = adapter.poll(job_id, context)
        if (last or {}).get("completed"):
            failure = (last or {}).get("failure")
            if failure is not None:
                message = failure.get("message") if isinstance(
                    failure, dict) else str(failure)
                _fail(f"I2V job {job_id} failed at the provider: "
                      f"{message}",
                      code="provider-error")
            return last
        if poll_interval_s:
            time.sleep(poll_interval_s)
    _fail(f"I2V job {job_id} did not complete after "
          f"{max_polls} polls",
          code="poll-timeout")


# ------------------------------------------------------------------
# Generated-clip verification
# ------------------------------------------------------------------

def verify_generated_clip(path, *, expected_duration_seconds,
                          expected_width=None, expected_height=None,
                          duration_tolerance_s=1.0,
                          ffprobe="ffprobe") -> dict:
    """Verify a provider-returned clip against the plan.

    The file must be an MP4 with an H.264 video stream, a
    measured duration within tolerance of the requested
    duration, and — when an expected geometry is given — the
    expected width and height. The native resolution is always
    recorded separately from any later upscale: a clip that
    needed resizing is reported with its native geometry here.
    """
    if not isinstance(path, str) or not path:
        _fail("generated clip path is missing",
              code="validation-failed")
    if not os.path.isfile(path):
        _fail(f"generated clip {path!r} does not exist",
              code="validation-failed")
    probe = pa.probe_media_file(path, ffprobe=ffprobe)
    format_name = probe.get("format_name") or ""
    if "mp4" not in format_name:
        _fail(f"generated clip {path!r} format is "
              f"{format_name!r}: expected an MP4 container",
              code="validation-failed")
    codec = probe.get("video_codec")
    if codec is None:
        _fail(f"generated clip {path!r} has no video stream",
              code="validation-failed")
    if codec != "h264":
        _fail(f"generated clip {path!r} video codec is "
              f"{codec!r}: expected h264",
              code="validation-failed")
    duration = probe.get("duration_seconds")
    if duration is None:
        _fail(f"generated clip {path!r} has no measurable "
              "duration",
              code="validation-failed")
    if abs(duration - float(expected_duration_seconds)) \
            > float(duration_tolerance_s):
        _fail(f"generated clip {path!r} duration is "
              f"{duration:.3f}s, expected "
              f"{expected_duration_seconds}s "
              f"(tolerance {duration_tolerance_s}s)",
              code="validation-failed")
    width = probe.get("width")
    height = probe.get("height")
    if expected_width is not None and width != expected_width:
        _fail(f"generated clip {path!r} width is {width}, "
              f"expected {expected_width}",
              code="validation-failed")
    if expected_height is not None and height != expected_height:
        _fail(f"generated clip {path!r} height is {height}, "
              f"expected {expected_height}",
              code="validation-failed")
    with open(path, "rb") as handle:
        raw = handle.read()
    return {"path": path, "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw), "format_name": format_name,
            "video_codec": codec,
            "audio_codec": probe.get("audio_codec"),
            "width": width, "height": height,
            "duration_seconds": duration,
            "frame_rate_rational": probe.get(
                "frame_rate_rational")}


# ------------------------------------------------------------------
# Motion validation by frame sampling
# ------------------------------------------------------------------

def _run_ffmpeg(argv, *, timeout_s=120):
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout_s)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _fail(f"ffmpeg failed: {exc}", code="local-tool-error")
    if proc.returncode != 0:
        _fail("ffmpeg failed: "
              f"{(proc.stderr or proc.stdout or '').strip()[:400]}",
              code="local-tool-error")
    return proc


def sample_frames(video_path, *, num_frames=8, out_dir,
                  ffmpeg="ffmpeg", ffprobe="ffprobe") -> list:
    """Sample evenly spaced frames as small grayscale PGM files.

    Returns the frame paths in time order. FFmpeg is required:
    when it is absent the sampling fails instead of skipping —
    motion is never assumed.
    """
    if not os.path.isfile(video_path):
        _fail(f"motion sampling input {video_path!r} does not "
              "exist",
              code="validation-failed")
    probe = pa.probe_media_file(video_path, ffprobe=ffprobe)
    duration = probe.get("duration_seconds")
    if duration is None or duration <= 0:
        _fail(f"motion sampling input {video_path!r} has no "
              "measurable duration",
              code="validation-failed")
    os.makedirs(out_dir, exist_ok=True)
    paths = []
    for index in range(max(2, int(num_frames))):
        stamp = duration * (index + 0.5) / max(2, int(num_frames))
        target = os.path.join(out_dir, f"frame-{index:02d}.pgm")
        _run_ffmpeg([ffmpeg, "-y", "-v", "error", "-ss",
                     f"{stamp:.3f}", "-i", video_path,
                     "-frames:v", "1", "-vf",
                     f"scale={SAMPLE_WIDTH}:{SAMPLE_HEIGHT},"
                     "format=gray",
                     target])
        paths.append(target)
    return paths


def _read_pgm(path):
    """(width, height, pixel bytes) of a P5 grayscale PGM."""
    with open(path, "rb") as handle:
        data = handle.read()
    if not data.startswith(b"P5"):
        _fail(f"frame file {path!r} is not a P5 PGM",
              code="local-tool-error")
    tokens = []
    pos = 2
    while len(tokens) < 3:
        while pos < len(data) and data[pos:pos + 1].isspace():
            pos += 1
        if pos < len(data) and data[pos:pos + 1] == b"#":
            while pos < len(data) and data[pos:pos + 1] != b"\n":
                pos += 1
            continue
        start = pos
        while pos < len(data) \
                and not data[pos:pos + 1].isspace():
            pos += 1
        tokens.append(data[start:pos])
    width = int(tokens[0])
    height = int(tokens[1])
    maxval = int(tokens[2])
    if maxval != 255:
        _fail(f"frame file {path!r} has maxval {maxval}, "
              "expected 255",
              code="local-tool-error")
    pos += 1
    pixels = data[pos:pos + width * height]
    if len(pixels) != width * height:
        _fail(f"frame file {path!r} is truncated",
              code="local-tool-error")
    return width, height, pixels


def _mean_abs_diff(first, second, region=None):
    """Mean absolute pixel difference over a region.

    ``region`` is (x0, y0, x1, y1) in pixel coordinates, or None
    for the whole frame. ``first``/``second`` are
    (width, height, pixel bytes) tuples.
    """
    width, height, a = first
    _, _, b = second
    if region is None:
        x0, y0, x1, y1 = 0, 0, width, height
    else:
        x0, y0, x1, y1 = region
    total = 0
    count = 0
    for y in range(y0, y1):
        base = y * width
        for x in range(x0, x1):
            total += abs(a[base + x] - b[base + x])
            count += 1
    return total / count if count else 0.0


def _best_shift_residual(first, second):
    """Best rigid-translation explanation of a frame pair.

    Searches pixel shifts dx, dy in [-SHIFT_SEARCH,
    +SHIFT_SEARCH] on the downscaled frames and returns
    ((dx, dy), residual mean abs diff). A residual below the
    still threshold at a non-zero shift means the pair differs
    only by a camera pan — a rigid move over a still, not
    subject motion.
    """
    width, height, a = first
    _, _, b = second
    best_shift = (0, 0)
    best_residual = None
    for dy in range(-SHIFT_SEARCH, SHIFT_SEARCH + 1):
        for dx in range(-SHIFT_SEARCH, SHIFT_SEARCH + 1):
            total = 0
            count = 0
            for y in range(height):
                y2 = y + dy
                if y2 < 0 or y2 >= height:
                    continue
                for x in range(width):
                    x2 = x + dx
                    if x2 < 0 or x2 >= width:
                        continue
                    total += abs(a[y * width + x]
                                 - b[y2 * width + x2])
                    count += 1
            if not count:
                continue
            residual = total / count
            if best_residual is None or residual < best_residual:
                best_residual = residual
                best_shift = (dx, dy)
    return best_shift, best_residual


def _classify_frame_pair(first, second) -> dict:
    """Classify one consecutive sampled-frame pair.

    Returns the measured region differences, the best-shift
    result, and the pair classification: ``static``,
    ``camera-only``, ``subject-motion`` or ``mixed``.
    """
    width, height, _ = first
    cx0, cy0 = width // 4, height // 4
    cx1, cy1 = width * 3 // 4, height * 3 // 4
    centre = _mean_abs_diff(first, second, (cx0, cy0, cx1, cy1))
    whole = _mean_abs_diff(first, second)
    # Border = everything outside the centre region.
    border_total = whole * width * height \
        - centre * (cx1 - cx0) * (cy1 - cy0)
    border_count = width * height - (cx1 - cx0) * (cy1 - cy0)
    border = border_total / border_count if border_count else 0.0
    shift, residual = _best_shift_residual(first, second)
    if whole < STILL_THRESHOLD:
        classification = "static"
        reason = ("sampled frames are effectively unchanged "
                  "(whole-frame difference below the still "
                  "threshold)")
    elif shift != (0, 0) and residual < STILL_THRESHOLD:
        classification = "camera-only"
        reason = ("the frame pair differs only by a rigid "
                  f"translation {shift}: a camera pan over a "
                  "still, not subject motion")
    elif centre < SUBJECT_THRESHOLD \
            and border >= CAMERA_THRESHOLD:
        classification = "camera-only"
        reason = ("movement lives at the frame edges while the "
                  "centre subject region is unchanged: a zoom "
                  "over a still, not subject motion")
    elif centre >= SUBJECT_THRESHOLD \
            and border < CAMERA_THRESHOLD:
        classification = "subject-motion"
        reason = ("the centre subject region changes while the "
                  "background stays still")
    else:
        classification = "mixed"
        reason = ("both the subject region and the background "
                  "change")
    return {"classification": classification, "reason": reason,
            "whole_diff": round(whole, 3),
            "centre_diff": round(centre, 3),
            "border_diff": round(border, 3),
            "best_shift": list(shift),
            "shift_residual": round(residual, 3)
            if residual is not None else None}


def classify_motion(frame_paths) -> dict:
    """Classify sampled frames into one motion verdict.

    Overall classification is the strongest pair verdict
    present: subject-motion beats mixed beats camera-only
    beats static. ``passes`` is True only for subject-motion
    and mixed — a static clip or a camera-only clip never
    passes, however long it is.
    """
    if len(frame_paths) < 2:
        _fail("motion classification needs at least two sampled "
              "frames",
              code="validation-failed")
    frames = [_read_pgm(path) for path in frame_paths]
    pairs = [_classify_frame_pair(frames[i], frames[i + 1])
             for i in range(len(frames) - 1)]
    present = {pair["classification"] for pair in pairs}
    if "subject-motion" in present:
        overall = "subject-motion"
    elif "mixed" in present:
        overall = "mixed"
    elif "camera-only" in present:
        overall = "camera-only"
    else:
        overall = "static"
    passes = overall in ("subject-motion", "mixed")
    if overall == "static":
        reason = ("no sampled frame pair shows movement: the "
                  "clip is a repeated still")
    elif overall == "camera-only":
        reason = ("movement is camera-only (pan or zoom over a "
                  "still): no subject or environment motion was "
                  "measured")
    elif overall == "subject-motion":
        reason = "subject-region movement measured"
    else:
        reason = "subject and background movement measured"
    return {"classification": overall, "passes": passes,
            "reason": reason, "pairs": pairs}


def validate_clip_motion(video_path, *, num_frames=8, work_dir,
                         ffmpeg="ffmpeg",
                         ffprobe="ffprobe") -> dict:
    """Sample a clip and classify its motion.

    Returns the classification dict. A clip that fails
    (static or camera-only) is reported with ``passes: False``
    and a reason — the caller decides the consequence (the R2
    driver refuses to accept a failing clip).
    """
    frames_dir = os.path.join(work_dir, "motion-frames")
    paths = sample_frames(video_path, num_frames=num_frames,
                          out_dir=frames_dir, ffmpeg=ffmpeg,
                          ffprobe=ffprobe)
    result = classify_motion(paths)
    result["frames_sampled"] = len(paths)
    return result


# ------------------------------------------------------------------
# Human text review (no OCR claim)
# ------------------------------------------------------------------

def record_human_text_review(clip_path, *, reviewer, text_found,
                             notes="") -> dict:
    """One human reviewer's on-screen-text verdict for a clip.

    Text detection is human review only: this module performs no
    OCR and never claims an automated text check.
    """
    if not isinstance(reviewer, str) or not reviewer:
        _fail("human text review needs a reviewer name",
              code="validation-failed")
    if not isinstance(text_found, bool):
        _fail("human text review needs a boolean text_found",
              code="validation-failed")
    return {"clip": clip_path, "reviewer": reviewer,
            "text_found": text_found, "notes": notes,
            "reviewed_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "method": "human-visual-review (no OCR)"}


def validate_human_text_reviews(reviews, clip_paths) -> list:
    """Human text-review errors (empty list = valid).

    Every clip needs a review, and no review may report text
    found. A missing review or a text-found review is an error
    naming the clip.
    """
    errors: list[str] = []
    if not isinstance(reviews, list):
        return ["human text reviews must be a list"]
    by_clip = {}
    for review in reviews:
        if isinstance(review, dict) and review.get("clip"):
            by_clip[review["clip"]] = review
    for clip in clip_paths or []:
        review = by_clip.get(clip)
        if review is None:
            errors.append(
                f"clip {clip!r} has no human text review: "
                "on-screen text must be checked by a human "
                "reviewer")
        elif review.get("text_found") is True:
            errors.append(
                f"clip {clip!r} has on-screen text reported by "
                f"reviewer {review.get('reviewer')!r}")
    return errors


# ------------------------------------------------------------------
# Post-generation character-drift review
# (CF-WO-P1-006-R2-PREFLIGHT)
#
# Elements conditioning is a provider input, not a guarantee:
# whether the generated frames actually kept the character's
# identity is decided AFTER generation, by a human reviewer
# looking at real frames. This record type carries those frame
# checks. It never carries a fake verdict: with no frame checks
# the overall verdict is None and the status is "incomplete";
# with checks it is "consistent" only when every check passed,
# "drift-found" when any check failed. No generated frames
# exist yet, so no review is completed.
# ------------------------------------------------------------------

DRIFT_REVIEW_VERDICTS = ("pass", "fail", "not-checked")


def record_character_drift_review(shot_id, clip_path, *,
                                  reviewer, frame_checks) -> dict:
    """One character-drift review record for a generated clip.

    ``frame_checks`` is a list of ``{"frame_time_seconds",
    "attribute", "verdict", "notes"}`` — one entry per frame
    the reviewer actually looked at. ``verdict`` is "pass",
    "fail" or "not-checked". The overall verdict is derived,
    never asserted: None ("incomplete") when there are no
    checks or any check is "not-checked", "drift-found" when
    any check failed, "consistent" only when every check
    passed.
    """
    if not isinstance(shot_id, str) or not shot_id:
        _fail("character drift review needs a shot_id",
              code="validation-failed")
    if not isinstance(clip_path, str) or not clip_path:
        _fail("character drift review needs a clip path",
              code="validation-failed")
    if not isinstance(reviewer, str) or not reviewer:
        _fail("character drift review needs a reviewer name",
              code="validation-failed")
    if not isinstance(frame_checks, list):
        _fail("character drift review needs a list of frame "
              "checks",
              code="validation-failed")
    checks = []
    for check_entry in frame_checks:
        if not isinstance(check_entry, dict):
            _fail("character drift frame check must be an object",
                  code="validation-failed")
        seconds = check_entry.get("frame_time_seconds")
        if isinstance(seconds, bool) \
                or not isinstance(seconds, (int, float)) \
                or seconds < 0:
            _fail("character drift frame check needs a "
                  "non-negative frame_time_seconds",
                  code="validation-failed")
        attribute = check_entry.get("attribute")
        if not isinstance(attribute, str) or not attribute:
            _fail("character drift frame check needs an "
                  "attribute name",
                  code="validation-failed")
        verdict = check_entry.get("verdict")
        if verdict not in DRIFT_REVIEW_VERDICTS:
            _fail("character drift frame check verdict must be "
                  "one of pass/fail/not-checked",
                  code="validation-failed")
        checks.append(
            {"frame_time_seconds": seconds, "attribute": attribute,
             "verdict": verdict,
             "notes": check_entry.get("notes") or ""})
    if not checks or any(c["verdict"] == "not-checked"
                         for c in checks):
        overall = None
        status = "incomplete"
    elif any(c["verdict"] == "fail" for c in checks):
        overall = "drift-found"
        status = "recorded"
    else:
        overall = "consistent"
        status = "recorded"
    return {"shot_id": shot_id, "clip": clip_path,
            "reviewer": reviewer, "frame_checks": checks,
            "overall_verdict": overall, "status": status,
            "reviewed_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "method": "human-visual-review of generated frames"}


# ------------------------------------------------------------------
# Script-derived counts (never fixed numbers)
# ------------------------------------------------------------------

def derive_project_counts(project, shots, voice_lines) -> dict:
    """Counts calculated from the script + shot list.

    Scenes, shots, keyframes, clips and lines are all derived
    from the inputs — no count is fixed in advance. The total
    video runtime is the sum of the per-shot clip durations.
    ``clip_duration_seconds`` is the single shared duration
    only when every shot carries the same numeric duration;
    with mixed durations (or any shot missing a numeric
    duration) it is None — the same pattern as the
    plan-level rate, which is a single value only when all
    shots share one. A non-numeric duration contributes
    nothing to the total and makes the shared duration None
    (the execution plan BLOCKS on it with an exact reason
    instead of this function raising).
    """
    shots = shots or []
    scene_ids = sorted({shot.get("scene_id") for shot in shots
                        if isinstance(shot, dict)})
    durations: list[float] = []
    total_video_seconds = 0.0
    for shot in shots:
        if not isinstance(shot, dict):
            continue
        duration = (shot.get("visual") or {}).get(
            "duration_seconds")
        if isinstance(duration, (int, float)) \
                and not isinstance(duration, bool):
            total_video_seconds += float(duration)
            durations.append(float(duration))
    clip_duration = None
    if durations and len(durations) == len(shots) \
            and all(d == durations[0] for d in durations):
        clip_duration = durations[0]
    i2v = (project or {}).get("i2v") or {}
    return {"scenes": len(scene_ids),
            "scene_ids": scene_ids,
            "shots": len(shots),
            "shot_ids": [shot.get("shot_id") for shot in shots
                         if isinstance(shot, dict)],
            "keyframes": len(shots),
            "clips": len(shots),
            "lines": len(voice_lines or []),
            "clip_duration_seconds": clip_duration,
            "total_video_seconds": total_video_seconds,
            "provider_id": i2v.get("provider_id") or PROVIDER_ID,
            "model": i2v.get("provider_model") or MODEL_ID}


# ------------------------------------------------------------------
# Execution planning (pure: never submits, never charges)
# ------------------------------------------------------------------

def _authorization_money(authorization, field):
    """An authorization money field as a float, or None."""
    if not isinstance(authorization, dict):
        return None
    amount = _decimal_or_none(authorization.get(field))
    return float(amount) if amount is not None else None


def _authorization_number(authorization, field):
    """An authorization numeric field as given, or None."""
    if not isinstance(authorization, dict):
        return None
    value = authorization.get(field)
    if isinstance(value, bool) or not isinstance(
            value, (int, float)):
        return None
    return value


def _blocked_generation(shot_id, reason, *, duration_seconds,
                        uses_elements, rate_usd_per_second,
                        estimated_cost_usd, output_profile=None):
    """One BLOCKED generation entry.

    Carries the shot's own (possibly None) duration, its rate
    and cost, and — when the project has an output profile —
    the expected output dimensions, so a blocked entry still
    records exactly what was priced and what was expected.
    """
    entry = {"shot_id": shot_id, "status": "blocked",
             "reason": reason,
             "duration_seconds": duration_seconds,
             "uses_elements": uses_elements,
             "rate_usd_per_second": rate_usd_per_second,
             "estimated_cost_usd": estimated_cost_usd}
    if output_profile is not None:
        entry["expected_width"] = output_profile["width"]
        entry["expected_height"] = output_profile["height"]
    return entry


def build_execution_plan(project, shots, *, authorization=None,
                         duration_seconds=None,
                         generate_audio=None,
                         identity_bindings=None,
                         workspace_root=None) -> dict:
    """Build the I2V execution plan for a project.

    The plan is READY only when the script is approved, every
    shot has a verified keyframe, every motion prompt is valid,
    and the authorization record covers the provider, model,
    operation, generation count and every transmitted asset.
    Otherwise the plan is BLOCKED with the exact reasons — and
    nothing is submitted, degraded, or substituted.

    Durations are per shot, always: each generation entry's
    ``duration_seconds`` and ``estimated_cost_usd`` come from
    that shot's own ``visual.duration_seconds`` (rate x that
    shot's duration, rounded to 3 decimals); ``total_seconds``
    is the sum of the valid per-shot durations; the retry
    reserve and worst-case spend derive from the per-shot
    costs. A shot whose duration is missing, non-numeric,
    fractional, or outside the provider duration enum (3-15 s)
    BLOCKS the plan with an exact reason — never silently
    substituted and never silently transformed.
    ``duration_seconds`` is retained only so existing callers
    keep working: it is IGNORED and never used as a cost or
    total input. Do not pass it expecting it to apply.

    Keyframe orientation is checked before any provider
    submission: when the project carries an ``output_profile``
    it is validated (see :func:`validate_output_profile`) and
    every generation entry carries its expected output
    dimensions (``expected_width`` / ``expected_height``);
    when ``workspace_root`` is given (or the keyframe path is
    absolute) each shot's keyframe file is validated against
    that profile via :func:`validate_source_image` and a
    non-conforming keyframe BLOCKS the plan. When no
    workspace_root is given a relative keyframe path cannot be
    resolved and the file check is skipped — the plan path
    always supplies one. A project with no output_profile
    keeps the legacy generic aspect-range behaviour.

    ``identity_bindings`` (optional) maps shot_id to a list of
    identity bindings for that shot. When it is given, every
    shot containing the recurring character must carry a valid
    approved binding (its reference asset ids join the
    authorization scope), and the generation entries carry the
    built ``elements`` array; a shot without the character
    carries no elements entry. A missing or pending reference
    BLOCKS the plan. When it is None (legacy path) no elements
    are built and the plan is unchanged.

    ``generate_audio``: when None (the default) the plan takes
    the project's own audio setting from
    ``project["i2v"]["generate_audio"]`` (default True when the
    key is absent or not a boolean). An explicit argument always
    wins over the project setting. The resolved value drives
    both the per-shot ``generate_audio`` flag and the pricing
    rate. Pricing is per shot, by elements usage: a shot that
    uses elements (a character identity binding) is priced at
    the with-elements tier (audio off $0.224/s, audio on
    $0.336/s, voice control $0.392/s); a shot without elements
    is priced at the base tier (audio off $0.112/s, audio on
    $0.168/s, voice control $0.196/s). Every generation entry
    carries ``uses_elements``, ``rate_usd_per_second`` and
    ``estimated_cost_usd``; the plan total is the exact Decimal
    sum of the per-shot costs, quantized to mill precision
    (USD 0.001) before authorization. The plan-level
    ``rate_usd_per_second`` is the single rate only when all
    shots share one rate, otherwise None.

    Monetary authorization: the plan carries ``plan_hash``
    (SHA-256 of the plan's material content, see
    :func:`compute_plan_hash`), ``retry_reserve_usd`` (one
    retry per shot), ``worst_case_cost_usd`` (initial cost +
    retry reserve) and ``planned_billable_attempts`` (initial
    generations plus one retry slot each). The authorization
    record must carry matching monetary limits and the same
    ``plan_hash``; otherwise the plan is BLOCKED. The
    authorized limits are also copied onto the plan
    (``authorized_max_*``) so execution enforces the retry
    budget at submission time.
    """
    project = project or {}
    if generate_audio is None:
        # Take the project's own audio setting (project["i2v"]
        # ["generate_audio"]); default True when the key is absent
        # or not a boolean. An explicit argument always wins.
        # (Preflight: the R2 project sets it false; the earlier
        # default-True pricing ignored the project setting and
        # priced the plan audio-on.)
        _i2v = project.get("i2v") or {}
        generate_audio = _i2v.get("generate_audio", True)
        if not isinstance(generate_audio, bool):
            generate_audio = True
    shots = shots or []
    project_id = project.get("project_id") or "unknown-project"
    counts = derive_project_counts(
        project, shots, project.get("voice_lines") or [])
    blocked: list[str] = []
    # The selected output profile is explicit and validated:
    # an invalid profile record blocks the plan, and a valid
    # one is carried on the plan (and on every generation
    # entry) so downstream clip validation knows the expected
    # output dimensions. A project with no output_profile
    # keeps the legacy generic aspect-range behaviour.
    output_profile = None
    raw_profile = project.get("output_profile")
    if raw_profile is not None:
        try:
            output_profile = validate_output_profile(raw_profile)
        except ImageToVideoError as exc:
            blocked.append(f"output profile: {exc}")
    script_status = project.get("script_status") or ""
    if isinstance(script_status, str) \
            and script_status.upper().startswith("DRAFT"):
        blocked.append(
            "script approval pending: the script + breakdown "
            "have not been approved by the user")
    text_errors = validate_text_overlay_policy(
        project.get("text_overlay_policy") or {})
    blocked += [f"text overlay policy: {err}"
                for err in text_errors]
    generations = []
    scope_asset_ids: set[str] = set()
    for shot in shots:
        if not isinstance(shot, dict):
            blocked.append("shot list carries a non-object shot")
            continue
        shot_id = shot.get("shot_id") or "unknown-shot"
        # Elements-aware pricing, computed here at the top of
        # the loop — before any continue — so every generation
        # entry, including blocked ones, carries its rate and
        # cost. A shot uses elements iff the plan carries
        # identity bindings AND this shot names a character AND
        # that shot has a non-empty binding list. Per-shot cost
        # and plan totals retain mill precision for authorization.
        shot_bindings = (identity_bindings.get(shot_id)
                         if identity_bindings is not None
                         else None)
        uses_elements = (
            identity_bindings is not None
            and bool(shot.get("character_id"))
            and isinstance(shot_bindings, list)
            and len(shot_bindings) > 0)
        shot_rate = kling_3_pro_rate_usd_per_second(
            generate_audio=bool(generate_audio),
            with_elements=uses_elements)
        # Per-shot duration: the ONLY duration input. A
        # missing, non-numeric, fractional or out-of-enum
        # duration blocks the plan with an exact reason — the
        # ignored global duration_seconds parameter is never
        # substituted. An unusable duration prices at 0.0: a
        # generation that cannot run has no cost.
        visual = shot.get("visual") or {}
        raw_duration = visual.get("duration_seconds")
        duration_errors = validate_shot_duration(raw_duration)
        if duration_errors:
            blocked += [f"shot {shot_id} duration: {err}"
                        for err in duration_errors]
            shot_duration = None
            shot_cost = 0.0
        else:
            shot_duration = int(raw_duration)
            shot_cost = float((Decimal(shot_duration)
                               * Decimal(str(shot_rate)))
                              .quantize(Decimal("0.001")))
        for ref_id in shot.get("reference_ids") or []:
            scope_asset_ids.add(str(ref_id))
        if visual.get("asset_id"):
            scope_asset_ids.add(str(visual["asset_id"]))
        keyframe = shot.get("keyframe") or {}
        if not keyframe.get("file") or not keyframe.get("sha256"):
            blocked.append(
                f"shot {shot_id} keyframe is pending generation "
                "after script approval")
            generations.append(_blocked_generation(
                shot_id, "keyframe pending",
                duration_seconds=shot_duration,
                uses_elements=uses_elements,
                rate_usd_per_second=shot_rate,
                estimated_cost_usd=shot_cost,
                output_profile=output_profile))
            continue
        if duration_errors:
            generations.append(_blocked_generation(
                shot_id, "duration invalid",
                duration_seconds=shot_duration,
                uses_elements=uses_elements,
                rate_usd_per_second=shot_rate,
                estimated_cost_usd=shot_cost,
                output_profile=output_profile))
            continue
        # Keyframe orientation, before any provider submission:
        # when the project carries an output profile and the
        # keyframe path resolves (absolute, or relative under
        # workspace_root), the file must conform to the profile.
        # A non-conforming keyframe BLOCKS the plan — it is
        # never stretched or converted to fit. A relative path
        # with no workspace_root cannot be resolved, so the
        # file check is skipped for that shot.
        if output_profile is not None:
            if os.path.isabs(keyframe["file"]):
                keyframe_path = keyframe["file"]
            elif workspace_root is not None:
                keyframe_path = os.path.join(
                    workspace_root, keyframe["file"])
            else:
                keyframe_path = None
            if keyframe_path is not None:
                if not os.path.isfile(keyframe_path):
                    blocked.append(
                        f"shot {shot_id} keyframe file "
                        f"{keyframe['file']!r} does not exist "
                        "under workspace_root "
                        f"{workspace_root!r}: a missing keyframe "
                        "blocks submission — it is never "
                        "silently substituted")
                    generations.append(_blocked_generation(
                        shot_id, "keyframe file missing",
                        duration_seconds=shot_duration,
                        uses_elements=uses_elements,
                        rate_usd_per_second=shot_rate,
                        estimated_cost_usd=shot_cost,
                        output_profile=output_profile))
                    continue
                try:
                    validate_source_image(
                        keyframe_path,
                        expected_sha256=keyframe["sha256"],
                        output_profile=output_profile)
                except ImageToVideoError as exc:
                    blocked.append(
                        f"shot {shot_id} keyframe does not "
                        "conform to the output profile: "
                        f"{exc}")
                    generations.append(_blocked_generation(
                        shot_id, "keyframe does not conform to "
                        "output profile",
                        duration_seconds=shot_duration,
                        uses_elements=uses_elements,
                        rate_usd_per_second=shot_rate,
                        estimated_cost_usd=shot_cost,
                        output_profile=output_profile))
                    continue
        motion_errors = validate_motion_prompt(
            shot.get("motion_prompt"))
        if motion_errors:
            blocked.append(
                f"shot {shot_id} motion prompt: "
                + "; ".join(motion_errors))
            generations.append(_blocked_generation(
                shot_id, "motion prompt invalid",
                duration_seconds=shot_duration,
                uses_elements=uses_elements,
                rate_usd_per_second=shot_rate,
                estimated_cost_usd=shot_cost,
                output_profile=output_profile))
            continue
        prompt = build_i2v_motion_prompt(shot["motion_prompt"])
        entry = {"shot_id": shot_id, "status": "ready",
                 "keyframe_file": keyframe["file"],
                 "keyframe_sha256": keyframe["sha256"],
                 "prompt": prompt,
                 "duration_seconds": shot_duration,
                 "generate_audio": bool(generate_audio),
                 "uses_elements": uses_elements,
                 "rate_usd_per_second": shot_rate,
                 "estimated_cost_usd": shot_cost}
        if output_profile is not None:
            entry["expected_width"] = output_profile["width"]
            entry["expected_height"] = output_profile["height"]
        if identity_bindings is not None:
            try:
                elements = build_shot_elements(
                    shot, identity_bindings,
                    workspace_root=workspace_root)
            except ImageToVideoError as exc:
                blocked.append(f"shot {shot_id} identity: {exc}")
                generations.append(_blocked_generation(
                    shot_id, "character reference missing or "
                    "pending",
                    duration_seconds=shot_duration,
                    uses_elements=uses_elements,
                    rate_usd_per_second=shot_rate,
                    estimated_cost_usd=shot_cost,
                    output_profile=output_profile))
                continue
            if elements is not None:
                try:
                    validate_fal_video_elements(elements, prompt)
                except Exception as exc:
                    blocked.append(
                        f"shot {shot_id} prompt/elements: {exc}")
                    generations.append(_blocked_generation(
                        shot_id, "prompt element references do "
                        "not match the elements array",
                        duration_seconds=shot_duration,
                        uses_elements=uses_elements,
                        rate_usd_per_second=shot_rate,
                        estimated_cost_usd=shot_cost,
                        output_profile=output_profile))
                    continue
                entry["elements"] = elements
                for binding in identity_bindings.get(shot_id) or []:
                    if isinstance(binding, dict):
                        frontal = binding.get("frontal") or {}
                        if frontal.get("asset_id"):
                            scope_asset_ids.add(
                                str(frontal["asset_id"]))
                        for ref in binding.get("additional") or []:
                            if isinstance(ref, dict) \
                                    and ref.get("asset_id"):
                                scope_asset_ids.add(
                                    str(ref["asset_id"]))
        key = idempotency_key(
            project_id, shot_id, PROVIDER_ID, MODEL_ID,
            keyframe["sha256"], prompt,
            duration_seconds=shot_duration,
            generate_audio=bool(generate_audio),
            elements=entry.get("elements"),
            output_profile=output_profile,
            rate_usd_per_second=shot_rate,
            request_options=entry.get("provider_request_options"))
        entry["idempotency_key"] = key
        generations.append(entry)
    # Plan cost is the sum of the per-shot costs (each priced
    # by its own elements usage AND its own duration), preserving
    # mill precision. Premature rounding to cents can understate
    # the actual sum of provider-priced shots. The plan-level rate is the single rate
    # only when all shots share one rate, otherwise None (a
    # mixed plan has no single rate). total_seconds is the sum
    # of the valid per-shot durations — never len(shots) x a
    # global duration; a shot with an unusable duration
    # contributes 0 and blocks the plan.
    total_seconds = float(sum(
        gen["duration_seconds"] for gen in generations
        if isinstance(gen.get("duration_seconds"), int)))
    plan_rates = {gen.get("rate_usd_per_second")
                  for gen in generations}
    plan_rate = plan_rates.pop() if len(plan_rates) == 1 else None
    plan_cost = float(sum(
        (Decimal(str(gen.get("estimated_cost_usd", 0.0)))
         for gen in generations), Decimal("0"))
        .quantize(Decimal("0.001")))
    # Retry reserve (one-retry-per-shot policy): one retry
    # costs the same as the initial generation for that shot,
    # so the reserve is the same sum as the planned initial
    # cost. Worst case is initial cost + retry reserve.
    retry_reserve = float(sum(
        (Decimal(str(gen.get("estimated_cost_usd", 0.0)))
         for gen in generations), Decimal("0"))
        .quantize(Decimal("0.001")))
    worst_case = float(
        (Decimal(str(plan_cost)) + Decimal(str(retry_reserve))
         ).quantize(Decimal("0.001")))
    # Planned billable attempts INCLUDING retry slots: one
    # initial attempt plus one retry slot per generation.
    planned_billable_attempts = 2 * len(generations)
    scope_asset_ids_sorted = sorted(scope_asset_ids)
    plan_hash_value = compute_plan_hash(
        project_id, PROVIDER_ID, MODEL_ID, OPERATION, generations,
        output_profile=output_profile,
        scope_asset_ids=scope_asset_ids_sorted)
    auth_errors = validate_authorization(
        authorization, provider_id=PROVIDER_ID, model=MODEL_ID,
        operation=OPERATION,
        required_generations=len(shots),
        scope_asset_ids=sorted(scope_asset_ids),
        plan_hash=plan_hash_value,
        planned_total_cost_usd=plan_cost,
        retry_reserve_usd=retry_reserve,
        planned_generated_seconds=total_seconds,
        planned_billable_attempts=planned_billable_attempts)
    blocked += [f"authorization: {err}" for err in auth_errors]
    plan = {"project_id": project_id,
            "provider_id": PROVIDER_ID, "model": MODEL_ID,
            "operation": OPERATION,
            "status": "BLOCKED" if blocked else "READY",
            "blocked_reasons": blocked,
            "counts": counts,
            "generations": generations,
            "output_profile": output_profile,
            "total_seconds": total_seconds,
            "rate_usd_per_second": plan_rate,
            "rate_source": RATE_SOURCE,
            "estimated_cost_usd": plan_cost,
            "retry_reserve_usd": retry_reserve,
            "worst_case_cost_usd": worst_case,
            "planned_billable_attempts": planned_billable_attempts,
            "plan_hash": plan_hash_value,
            "scope_asset_ids": scope_asset_ids_sorted,
            "authorization_fingerprint":
                compute_authorization_fingerprint(authorization),
            # The authorized limits this plan was validated
            # against, so the execution path can enforce the
            # retry budget at submission time. None when no
            # authorization record was supplied.
            "authorized_max_total_spend_usd":
                _authorization_money(
                    authorization, "max_total_spend_usd"),
            "authorized_max_retry_spend_usd":
                _authorization_money(
                    authorization, "max_retry_spend_usd"),
            "authorized_max_generated_seconds":
                _authorization_number(
                    authorization, "max_generated_seconds"),
            "authorized_max_billable_attempts":
                _authorization_number(
                    authorization, "max_billable_attempts"),
            # Retention truth for this endpoint: ZDR is
            # UNCONFIRMED and is never claimed; the request
            # carries X-Fal-Store-IO: 0 and the fal CDN v3
            # lifecycle/ACL headers (see retention_truth_table).
            "zdr_status": ZDR_STATUS}
    return plan


# ------------------------------------------------------------------
# Execution (authorized only — refuses a BLOCKED plan)
# ------------------------------------------------------------------

def execute_i2v_plan(plan, *, authorization=None, adapter,
                     delivery_root, ledger,
                     output_dir, work_dir, registry=None,
                     poll_interval_s=5, max_polls=60,
                     ffprobe="ffprobe", ffmpeg="ffmpeg") -> dict:
    """Execute a READY plan through the provider adapter.

    Submits each generation (idempotent via the ledger), polls
    to completion, retrieves the clip through the adapter's
    secure URL policy, verifies the clip (type, duration,
    geometry, codec) and its motion, and registers it. A BLOCKED
    plan raises with code ``authorization-denied`` before any
    submission. A failed or motion-rejected clip raises and
    stops the run — no partial final video is ever assembled
    from a failed clip.
    """
    if not isinstance(plan, dict) or plan.get("status") != "READY":
        reasons = (plan or {}).get("blocked_reasons") or [
            "plan is not READY"]
        raise ImageToVideoError(
            ["image-to-video plan is BLOCKED:"] + list(reasons),
            code="authorization-denied")
    errors, plan_metrics, auth_limits, plan_keys = \
        _execution_plan_authorization(plan, authorization)
    if errors:
        raise ImageToVideoError(
            ["image-to-video execution authorization denied:"] + errors,
            code="authorization-denied")
    project_id = plan["project_id"]
    registry = dict(registry or {})
    executed = []
    for generation in plan.get("generations") or []:
        # Recompute from the mutable in-memory objects immediately before
        # every shot, not merely when the plan was first built.
        errors, plan_metrics, auth_limits, plan_keys = \
            _execution_plan_authorization(plan, authorization)
        if errors:
            raise ImageToVideoError(
                ["image-to-video execution authorization denied:"] + errors,
                code="authorization-denied")
        shot_id = generation["shot_id"]
        keyframe_path = os.path.join(
            delivery_root, generation["keyframe_file"])
        validated = validate_source_image(
            keyframe_path,
            expected_sha256=generation["keyframe_sha256"],
            output_profile=plan.get("output_profile"),
            ffprobe=ffprobe)
        start_image_url = keyframe_data_uri(validated)
        built = build_i2v_request(
            PROVIDER_ID, MODEL_ID, prompt=generation["prompt"],
            start_image_url=start_image_url,
            duration_seconds=generation["duration_seconds"],
            generate_audio=generation["generate_audio"],
            elements=generation.get("elements"))
        packet = {"model": MODEL_ID,
                  "canonical_instruction": generation["prompt"],
                  "task_id": f"{project_id}-{shot_id}",
                  # The adapter-served task type is
                  # "video-generation" (see HttpProviderAdapter
                  # capabilities); the operation
                  # "generate-video-from-image" is the authorized
                  # operation recorded on the plan and the
                  # authorization record, not the adapter task
                  # type.
                  "task_type": "video-generation"}
        # The adapter builds its request from packet + context
        # through the provider contract, so the context must
        # carry the I2V inputs — otherwise the adapter cannot
        # rebuild the contract-built request.
        context = {"execution_id": f"i2v-{project_id}-{shot_id}",
                   "idempotency_key":
                       generation["idempotency_key"],
                   "start_image_url": start_image_url,
                   "duration": str(generation["duration_seconds"]),
                   "generate_audio": generation["generate_audio"]}
        if generation.get("elements") is not None:
            # Elements travel in the context too, so the
            # adapter's contract rebuild matches the
            # contract-built request exactly.
            context["elements"] = generation["elements"]
        request = adapter.translate(packet, context)
        if request.get("contract_request") != built:
            _fail(f"shot {shot_id}: adapter translation does not "
                  "match the contract-built request",
                  code="local-tool-error")
        submitted = _submit_i2v_generation(
            adapter, request, context, ledger=ledger,
            key=generation["idempotency_key"],
            attempt_cost_usd=(Decimal(str(
                generation["duration_seconds"])) * Decimal(str(
                    generation["rate_usd_per_second"]))),
            max_retry_spend_usd=auth_limits[
                "max_retry_spend_usd"],
            max_attempts_per_key=2,
            spend_limits={
                "plan_keys": plan_keys,
                "max_total_spend_usd": auth_limits[
                    "max_total_spend_usd"],
                "max_retry_spend_usd": auth_limits[
                    "max_retry_spend_usd"],
                "max_billable_attempts": auth_limits[
                    "max_billable_attempts"]})
        job_id = submitted["job_id"]
        # The poll path needs the queue URLs from the submit
        # response (fal.ai has no poll template): carry them in
        # the poll context, never drop them.
        context = {**context,
                   "status_url": submitted.get("status_url"),
                   "response_url": submitted.get("response_url"),
                   "cancel_url": submitted.get("cancel_url")}
        result = poll_i2v_generation(
            adapter, job_id, context, max_polls=max_polls,
            poll_interval_s=poll_interval_s)
        artifact = (result or {}).get("output") or {}
        clip_rel = artifact.get("path")
        if not clip_rel:
            _fail(f"shot {shot_id}: provider job {job_id} "
                  "completed without an output artifact",
                  code="malformed-output")
        clip_path = clip_rel if os.path.isabs(clip_rel) \
            else os.path.join(delivery_root, clip_rel)
        if not os.path.isfile(clip_path):
            clip_path = os.path.join(output_dir,
                                     os.path.basename(clip_rel))
        verified = verify_generated_clip(
            clip_path,
            expected_duration_seconds=generation[
                "duration_seconds"],
            expected_width=generation.get("expected_width", 1080),
            expected_height=generation.get(
                "expected_height", 1920),
            ffprobe=ffprobe)
        motion = validate_clip_motion(
            clip_path, work_dir=os.path.join(work_dir, shot_id),
            ffmpeg=ffmpeg, ffprobe=ffprobe)
        if not motion["passes"]:
            _fail(f"shot {shot_id}: generated clip failed motion "
                  f"validation ({motion['classification']}): "
                  f"{motion['reason']}",
                  code="motion-validation-failed")
        record = pa.new_asset_record(
            asset_id=f"i2v-{shot_id}", project_id=project_id,
            shot_id=shot_id, asset_type="video-clip",
            provider=PROVIDER_ID, provider_status="EXERCISED",
            path=os.path.basename(clip_path),
            mime_type="video/mp4",
            provenance="FROM_APPROVED_PROJECT_CANON",
            license_class="original")
        record["generation"] = {
            "method": "provider-generated image-to-video",
            "provider": PROVIDER_ID, "model": MODEL_ID,
            "provider_job_id": job_id,
            "keyframe_sha256": generation["keyframe_sha256"],
            "native_width": verified["width"],
            "native_height": verified["height"],
            "native_duration_seconds": verified[
                "duration_seconds"],
            "motion_classification": motion["classification"]}
        record = pa.verify_asset(record, os.path.dirname(clip_path))
        registry = pa.register_asset(registry, record)
        executed_entry = {
            "shot_id": shot_id, "provider_job_id": job_id,
            "clip_sha256": verified["sha256"],
            "clip_bytes": verified["bytes"],
            "native_width": verified["width"],
            "native_height": verified["height"],
            "duration_seconds": verified["duration_seconds"],
            "motion_classification": motion["classification"]}
        # The original provider result URL, recorded in redacted
        # form only (scheme://host/path — the query string is
        # never stored). The adapter records it during retrieve().
        result_url = getattr(adapter, "last_result_url_record",
                             None)
        if isinstance(result_url, dict):
            executed_entry["provider_result_url"] = result_url
        executed.append(executed_entry)
    return {"project_id": project_id, "status": "completed",
            "generations": executed, "registry": registry}
