#!/usr/bin/env python3
"""Preflight R1 media tests (CF-P1-006-R2-PREFLIGHT-R1-MEDIA).

Covers corrections C (keyframe orientation) and D (per-shot
duration) on top of the R2 I2V runtime:

* the selected output profile is explicit and validated
  (9:16, 1080x1920); keyframes must conform to it BEFORE any
  provider submission — a 1920x1080 landscape keyframe is
  rejected under the portrait profile, a non-conforming image
  is never silently stretched or converted (no auto-conversion
  is implemented), and generation entries carry the expected
  output dimensions for downstream clip validation;
* per-shot durations drive the execution plan, the provider
  request, the per-shot cost, the total generated seconds, the
  retry reserve and the worst-case spend — a missing,
  non-numeric, fractional or out-of-enum (3-15 s) duration
  BLOCKS the plan with an exact reason, never silently
  replaced by a global duration;
* ``derive_project_counts`` reports ``clip_duration_seconds``
  as the single shared duration only when all shots share one
  duration, else None.

FFmpeg/ffprobe are REQUIRED: when they are absent the suite
fails (exit 1) instead of skipping. All generated media lives
in tempfile dirs. No test here calls a paid provider: the
adapter used for execution tests is a counting mock (labelled
mock in every check name that uses it), and invalid images
cause ZERO adapter submissions. No test generates a real
character image: fixture keyframes are FFmpeg-generated
frames.
"""

import hashlib
import os
import subprocess
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
ROOT_ABS = os.path.abspath(ROOT)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
from runtime import image_to_video as iv  # noqa: E402

PROJECT_ID = "p1006-r2-photorealistic-image-to-video"
PORTRAIT_PROFILE = {"aspect_ratio": "9:16", "width": 1080,
                    "height": 1920}
LANDSCAPE_PROFILE = {"aspect_ratio": "16:9", "width": 1920,
                     "height": 1080}

failures = []
_checks = [0]


def check(name, cond, detail=""):
    _checks[0] += 1
    if cond:
        print(f"PASS {name}")
    else:
        print(f"FAIL {name} {detail}")
        failures.append(name)


def expect_error(label, fn, kinds=(Exception,)):
    try:
        fn()
    except kinds:
        check(label, True)
        return None
    except Exception as exc:  # noqa: BLE001 - any other error fails
        check(label, False, f"raised {type(exc).__name__}: {exc}")
        return None
    check(label, False, "operation succeeded instead of refusing")
    return None


def run_ffmpeg(argv, label):
    proc = subprocess.run(argv, capture_output=True, text=True,
                          timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(
            f"{label} failed: {(proc.stderr or '').strip()[:400]}")
    return proc


def make_png(path, width=1080, height=1920):
    run_ffmpeg(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                "-i", f"testsrc2=size={width}x{height}:duration=0.1",
                "-frames:v", "1", path], "fixture png")


def make_mp4(path, width=1080, height=1920, seconds=6):
    run_ffmpeg(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                "-i", f"testsrc2=size={width}x{height}:rate=30:"
                f"duration={seconds}",
                "-t", str(seconds), "-c:v", "libx264",
                "-pix_fmt", "yuv420p", path], "fixture mp4")


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def motion_prompt(**overrides):
    prompt = {
        "subject": "Nadia (@Element1) lights the round paper "
                   "lantern",
        "face": "She looks down, blinking slowly, focused.",
        "body": "She leans slightly over the table, settled.",
        "hand_prop": "Both hands cup the flame and steady it.",
        "hair_cloth": "Her hair and shirt move in the breeze.",
        "environment": "The dawn sky brightens behind her.",
        "camera": "Steady medium shot, drifting in slowly.",
    }
    prompt.update(overrides)
    return prompt


def valid_auth(scope, max_generations=2, plan_hash=None):
    return {"authorized_by": "test-user",
            "provider_id": iv.PROVIDER_ID,
            "model": iv.MODEL_ID,
            "operation": iv.OPERATION,
            "max_generations": max_generations,
            "scope": list(scope),
            "max_total_spend_usd": 2.91,
            "max_retry_spend_usd": 2.91,
            "max_generated_seconds": 13,
            "max_billable_attempts": 4,
            "plan_hash": plan_hash}


def auth_for_plan(proj, shots, scope, *, max_generations=2,
                  **plan_kwargs):
    """A full monetary authorization for one exact plan.

    Builds a draft plan with authorization=None, reads its
    plan_hash and computed limits, and returns an authorization
    carrying them. Generations never depend on the
    authorization, so the draft hash equals the final hash.
    (R1 integration: the monetary authorization of correction
    A requires every READY plan's authorization to name its
    exact plan hash and cover its exact cost, seconds and
    billable attempts.)
    """
    draft = iv.build_execution_plan(
        proj, shots, authorization=None, **plan_kwargs)
    return {"authorized_by": "test-user",
            "provider_id": iv.PROVIDER_ID,
            "model": iv.MODEL_ID,
            "operation": iv.OPERATION,
            "max_generations": max_generations,
            "scope": list(scope),
            "max_total_spend_usd": draft["estimated_cost_usd"],
            "max_retry_spend_usd": draft["retry_reserve_usd"],
            "max_generated_seconds": draft["total_seconds"],
            "max_billable_attempts":
                draft["planned_billable_attempts"],
            "plan_hash": draft["plan_hash"]}


def ref_record(asset_id, path, sha, status="approved",
               permitted=True):
    return {"asset_id": asset_id, "path": path, "sha256": sha,
            "mime": "image/png", "status": status,
            "transmission_permitted": permitted}


def binding(character_id, frontal, additional):
    return {"character_id": character_id, "frontal": frontal,
            "additional": list(additional)}


def shot(shot_id="s1", scene_id="SC1", duration=6,
         keyframe_file=None, keyframe_sha=None,
         character_id="DEMO-CHAR-002"):
    visual = {"kind": "i2v-clip"}
    if duration is not None:
        visual["duration_seconds"] = duration
    entry = {"shot_id": shot_id, "scene_id": scene_id,
             "reference_ids": ["ref-nadia-front"],
             "visual": visual,
             "keyframe": {"file": keyframe_file,
                          "sha256": keyframe_sha,
                          "status": "pending-generation-after-"
                          "script-approval" if keyframe_file is None
                          else "generated"},
             "motion_prompt": motion_prompt()}
    if character_id is not None:
        entry["character_id"] = character_id
    return entry


def project(output_profile=PORTRAIT_PROFILE, voice_lines=None):
    return {"project_id": PROJECT_ID,
            "script_status": "APPROVED",
            "text_overlay_policy": iv.TEXT_OVERLAY_POLICY,
            "output_profile": output_profile,
            "voice_lines": voice_lines or [{"line_id": "l1"},
                                           {"line_id": "l2"}]}


class CountingMockAdapter:
    """Counting mock I2V adapter (labelled mock): counts
    submissions, records the per-shot durations it was asked
    to generate, and replays duration-matched mock clips.
    Never touches a network."""

    def __init__(self, *, clips_by_shot):
        self.clips_by_shot = dict(clips_by_shot)
        self.submit_calls = 0
        self.poll_calls = 0
        self.submitted_durations = []

    def translate(self, packet, context):
        built = iv.build_i2v_request(
            iv.PROVIDER_ID, iv.MODEL_ID,
            prompt=packet["canonical_instruction"],
            start_image_url=context["start_image_url"],
            duration_seconds=int(context.get("duration", "6")),
            generate_audio=context.get("generate_audio", True),
            elements=context.get("elements"))
        return {"contract_request": built}

    def submit(self, request, context):
        self.submit_calls += 1
        self.submitted_durations.append(context.get("duration"))
        return {"provider_job_id": "mock-job-001",
                "completed": False, "output": None, "failure": None,
                "status_url": "https://mock.invalid/status",
                "response_url": "https://mock.invalid/response",
                "cancel_url": "https://mock.invalid/cancel"}

    def poll(self, job_id, context):
        self.poll_calls += 1
        execution_id = context.get("execution_id") or ""
        shot_id = execution_id.rsplit("-", 1)[-1]
        return {"completed": True,
                "output": {"path": self.clips_by_shot[shot_id]},
                "failure": None}


def run_checks():
    tmpdir = tempfile.mkdtemp(prefix="cf-p1006-r2-r1-media-")
    try:
        return _run_checks(tmpdir)
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)


def _run_checks(tmpdir):
    # ---- output-profile validation -----------------------------
    normalized = iv.validate_output_profile(PORTRAIT_PROFILE)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-valid",
          normalized == {"aspect_ratio": "9:16", "width": 1080,
                         "height": 1920, "aspect": 0.5625})
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-inconsistent",
        lambda: iv.validate_output_profile(
            {"aspect_ratio": "9:16", "width": 1920,
             "height": 1080}))
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-zero-width",
        lambda: iv.validate_output_profile(
            {"aspect_ratio": "9:16", "width": 0,
             "height": 1920}))
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-negative-height",
        lambda: iv.validate_output_profile(
            {"aspect_ratio": "9:16", "width": 1080,
             "height": -1920}))
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-bad-ratio",
        lambda: iv.validate_output_profile(
            {"aspect_ratio": "9/16", "width": 1080,
             "height": 1920}))
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-not-object",
        lambda: iv.validate_output_profile("9:16"))
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-derived",
          iv.validate_output_profile(
              {"width": 1080, "height": 1920})
          == {"aspect_ratio": "9:16", "width": 1080,
              "height": 1920, "aspect": 0.5625})
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-profile-16x9-valid",
          iv.validate_output_profile(LANDSCAPE_PROFILE)
          == {"aspect_ratio": "16:9", "width": 1920,
              "height": 1080, "aspect": 1920 / 1080})

    # ---- keyframe orientation: valid 9:16 keyframes pass ------
    full_path = os.path.join(tmpdir, "keyframe-full.png")
    make_png(full_path, width=1080, height=1920)
    full_sha = sha256_file(full_path)
    full_info = iv.validate_source_image(
        full_path, expected_sha256=full_sha,
        output_profile=PORTRAIT_PROFILE)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-1080x1920",
          full_info["width"] == 1080
          and full_info["height"] == 1920
          and full_info["expected_width"] == 1080
          and full_info["expected_height"] == 1920
          and full_info["output_profile"]["aspect_ratio"] == "9:16")
    small_path = os.path.join(tmpdir, "keyframe-small.png")
    make_png(small_path, width=540, height=960)
    small_info = iv.validate_source_image(
        small_path, output_profile=PORTRAIT_PROFILE)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-540x960",
          small_info["width"] == 540
          and small_info["height"] == 960
          and small_info["expected_width"] == 1080
          and small_info["expected_height"] == 1920)
    # One-pixel rounding passes: FFmpeg rounds the odd 1079
    # width to 1078, which is 0.0010 off 9:16 — inside the
    # 0.005 tolerance.
    rounding_path = os.path.join(tmpdir, "keyframe-rounding.png")
    make_png(rounding_path, width=1079, height=1920)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-rounding",
          iv.validate_source_image(
              rounding_path,
              output_profile=PORTRAIT_PROFILE)["width"] == 1078)

    # ---- keyframe orientation: landscape + mismatches fail -----
    landscape_path = os.path.join(tmpdir, "keyframe-wide.png")
    make_png(landscape_path, width=1920, height=1080)
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-landscape",
        lambda: iv.validate_source_image(
            landscape_path, output_profile=PORTRAIT_PROFILE))
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-16x9-profile",
        lambda: iv.validate_source_image(
            full_path, output_profile=LANDSCAPE_PROFILE))
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-9x16-vs-16x9",
        lambda: iv.validate_source_image(
            landscape_path, output_profile=PORTRAIT_PROFILE))
    # 5:9 (1000x1800, aspect 0.5556) is 0.0069 off 9:16: the
    # nearest distinct standard ratio still fails the 0.005
    # tolerance — the tolerance is tight, not a loose band.
    near_path = os.path.join(tmpdir, "keyframe-5x9.png")
    make_png(near_path, width=1000, height=1800)
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-5x9-rejected",
        lambda: iv.validate_source_image(
            near_path, output_profile=PORTRAIT_PROFILE))

    # ---- invalid dimensions + non-image under the profile ------
    tiny_path = os.path.join(tmpdir, "keyframe-tiny.png")
    make_png(tiny_path, width=200, height=356)
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-below-minimum",
        lambda: iv.validate_source_image(
            tiny_path, output_profile=PORTRAIT_PROFILE))
    text_file = os.path.join(tmpdir, "not-image.txt")
    with open(text_file, "w", encoding="utf-8") as handle:
        handle.write("this is not an image")
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-non-image",
        lambda: iv.validate_source_image(
            text_file, output_profile=PORTRAIT_PROFILE))

    # ---- legacy generic range ONLY with no profile -------------
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-legacy-landscape",
          iv.validate_source_image(landscape_path)["width"] == 1920
          and iv.validate_source_image(landscape_path)["height"]
          == 1080)
    wide_path = os.path.join(tmpdir, "keyframe-very-wide.png")
    make_png(wide_path, width=1000, height=100)
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-legacy-range-kept",
        lambda: iv.validate_source_image(wide_path))

    # ---- per-shot duration validation --------------------------
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-valid",
          iv.validate_shot_duration(6) == []
          and iv.validate_shot_duration(3) == []
          and iv.validate_shot_duration(15) == []
          and iv.validate_shot_duration(6.0) == [])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-missing",
          iv.validate_shot_duration(None) != []
          and iv.validate_shot_duration("six") != [])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-range",
          iv.validate_shot_duration(2) != []
          and iv.validate_shot_duration(20) != []
          and iv.validate_shot_duration(0) != [])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-fraction",
          iv.validate_shot_duration(6.5) != [])

    # ---- mixed-duration plan: entries, totals, costs -----------
    delivery_root = os.path.join(tmpdir, "delivery")
    os.makedirs(delivery_root)
    kf_s1 = os.path.join(delivery_root, "keyframe-s1.png")
    make_png(kf_s1, width=1080, height=1920)
    kf_s2 = os.path.join(delivery_root, "keyframe-s2.png")
    make_png(kf_s2, width=540, height=960)
    kf_s1_sha = sha256_file(kf_s1)
    kf_s2_sha = sha256_file(kf_s2)
    frontal_path = os.path.join(tmpdir, "ref-front.png")
    angle_path = os.path.join(tmpdir, "ref-angle-1.png")
    make_png(frontal_path, width=576, height=1024)
    make_png(angle_path, width=576, height=1024)
    frontal_sha = sha256_file(frontal_path)
    angle_sha = sha256_file(angle_path)
    good = binding(
        "DEMO-CHAR-002",
        ref_record("ref-nadia-front", frontal_path, frontal_sha),
        [ref_record("ref-nadia-angle-1", angle_path, angle_sha),
         ref_record("ref-nadia-angle-2", angle_path, angle_sha)])
    scope = ["ref-nadia-front", "ref-nadia-angle-1",
             "ref-nadia-angle-2"]
    mixed_shots = [
        shot("s1", "SC1", duration=5,
             keyframe_file="keyframe-s1.png",
             keyframe_sha=kf_s1_sha),
        shot("s2", "SC2", duration=8,
             keyframe_file="keyframe-s2.png",
             keyframe_sha=kf_s2_sha),
    ]
    mixed_auth = auth_for_plan(
        project(), mixed_shots, scope, generate_audio=False,
        identity_bindings={"s1": [good], "s2": [good]},
        workspace_root=delivery_root)
    mixed_plan = iv.build_execution_plan(
        project(), mixed_shots, authorization=mixed_auth,
        generate_audio=False, identity_bindings={"s1": [good],
                                                 "s2": [good]},
        workspace_root=delivery_root)
    gens = mixed_plan["generations"]
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mixed-plan-ready",
          mixed_plan["status"] == "READY",
          str(mixed_plan.get("blocked_reasons")))
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mixed-entries",
          len(gens) == 2
          and gens[0]["duration_seconds"] == 5
          and gens[1]["duration_seconds"] == 8
          and gens[0]["estimated_cost_usd"] == 1.120
          and gens[1]["estimated_cost_usd"] == 1.792
          and gens[0]["rate_usd_per_second"] == 0.224
          and gens[1]["rate_usd_per_second"] == 0.224,
          str(gens))
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mixed-totals",
          mixed_plan["total_seconds"] == 13.0
          and mixed_plan["estimated_cost_usd"] == 2.912
          and mixed_plan["rate_usd_per_second"] == 0.224
          and mixed_plan["counts"]["total_video_seconds"] == 13.0
          and mixed_plan["counts"]["clip_duration_seconds"] is None,
          str(mixed_plan.get("total_seconds")))
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mixed-expected-dims",
          all(gen.get("expected_width") == 1080
              and gen.get("expected_height") == 1920
              for gen in gens)
          and mixed_plan["output_profile"]["aspect_ratio"] == "9:16")
    # Plan total, retry reserve and worst case all derive from
    # the same per-shot costs: one retry per shot costs the
    # plan total again, so worst case is 2x the plan total.
    per_shot_total = round(sum(gen["estimated_cost_usd"]
                               for gen in gens), 3)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mixed-cost-agrees",
          per_shot_total == 2.912
          and mixed_plan["estimated_cost_usd"]
          == round(per_shot_total, 3)
          and round(per_shot_total * 2, 3) == 5.824)
    # Authorization agrees: a budget of 2 covers the 2 shots;
    # a budget of 1 does not.
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mixed-auth-budget",
          iv.validate_authorization(
              mixed_auth, provider_id=iv.PROVIDER_ID,
              model=iv.MODEL_ID, operation=iv.OPERATION,
              required_generations=2,
              scope_asset_ids=sorted(set(scope)),
              plan_hash=mixed_plan["plan_hash"],
              planned_total_cost_usd=2.912,
              retry_reserve_usd=2.912,
              planned_generated_seconds=13.0,
              planned_billable_attempts=4) == [])
    short_plan = iv.build_execution_plan(
        project(), mixed_shots,
        authorization=auth_for_plan(
            project(), mixed_shots, scope, max_generations=1,
            generate_audio=False, identity_bindings={"s1": [good],
                                                     "s2": [good]},
            workspace_root=delivery_root),
        generate_audio=False, identity_bindings={"s1": [good],
                                                 "s2": [good]},
        workspace_root=delivery_root)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mixed-auth-short",
          short_plan["status"] == "BLOCKED"
          and any("authorization" in r
                  for r in short_plan["blocked_reasons"]))

    # ---- the global duration parameter is ignored --------------
    ignored_plan = iv.build_execution_plan(
        project(), mixed_shots, authorization=mixed_auth,
        duration_seconds=99, generate_audio=False,
        identity_bindings={"s1": [good], "s2": [good]},
        workspace_root=delivery_root)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-global-ignored",
          ignored_plan["status"] == "READY"
          and ignored_plan["total_seconds"] == 13.0
          and ignored_plan["estimated_cost_usd"] == 2.912
          and [gen["duration_seconds"]
               for gen in ignored_plan["generations"]] == [5, 8],
          str(ignored_plan.get("total_seconds")))

    # ---- mixed plan executes with per-shot durations -----------
    output_dir = os.path.join(tmpdir, "outputs")
    os.makedirs(output_dir)
    clip_5s = os.path.join(output_dir, "mock-s1.mp4")
    clip_8s = os.path.join(output_dir, "mock-s2.mp4")
    make_mp4(clip_5s, seconds=5)
    make_mp4(clip_8s, seconds=8)
    mock_exec = CountingMockAdapter(
        clips_by_shot={"s1": clip_5s, "s2": clip_8s})
    executed = iv.execute_i2v_plan(
        mixed_plan, authorization=mixed_auth, adapter=mock_exec,
        delivery_root=delivery_root,
        ledger=iv.SubmissionLedger(os.path.join(tmpdir, "media-ledger.json")),
        output_dir=output_dir,
        work_dir=os.path.join(tmpdir, "exec-work"),
        poll_interval_s=0)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-mock-execute-mixed",
          executed["status"] == "completed"
          and mock_exec.submit_calls == 2
          and mock_exec.submitted_durations == ["5", "8"]
          and [gen["duration_seconds"]
               for gen in executed["generations"]] == [5.0, 8.0])

    # ---- out-of-range / missing / fractional durations block ---
    def blocked_plan(shots):
        plan = iv.build_execution_plan(
            project(), shots,
            authorization=auth_for_plan(
                project(), shots, scope, generate_audio=False,
                identity_bindings={s["shot_id"]: [good]
                                   for s in shots},
                workspace_root=delivery_root),
            generate_audio=False,
            identity_bindings={s["shot_id"]: [good]
                               for s in shots},
            workspace_root=delivery_root)
        return plan

    range_plan = blocked_plan([
        shot("s1", "SC1", duration=2,
             keyframe_file="keyframe-s1.png",
             keyframe_sha=kf_s1_sha),
        shot("s2", "SC2", duration=20,
             keyframe_file="keyframe-s2.png",
             keyframe_sha=kf_s2_sha)])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-range-blocks",
          range_plan["status"] == "BLOCKED"
          and any("2s" in r and "outside the provider duration "
                  "enum" in r
                  for r in range_plan["blocked_reasons"])
          and any("20s" in r and "outside the provider duration "
                  "enum" in r
                  for r in range_plan["blocked_reasons"]),
          str(range_plan.get("blocked_reasons")))
    missing_plan = blocked_plan([
        shot("s1", "SC1", duration=None,
             keyframe_file="keyframe-s1.png",
             keyframe_sha=kf_s1_sha)])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-missing-blocks",
          missing_plan["status"] == "BLOCKED"
          and any("duration" in r and "missing or not a number" in r
                  for r in missing_plan["blocked_reasons"])
          and missing_plan["generations"][0]["duration_seconds"]
          is None,
          str(missing_plan.get("blocked_reasons")))
    nonnum_plan = blocked_plan([
        shot("s1", "SC1", duration="six",
             keyframe_file="keyframe-s1.png",
             keyframe_sha=kf_s1_sha)])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-nonnum-blocks",
          nonnum_plan["status"] == "BLOCKED"
          and any("duration" in r and "missing or not a number" in r
                  for r in nonnum_plan["blocked_reasons"]))
    fraction_plan = blocked_plan([
        shot("s1", "SC1", duration=6.5,
             keyframe_file="keyframe-s1.png",
             keyframe_sha=kf_s1_sha)])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-duration-fraction-blocks",
          fraction_plan["status"] == "BLOCKED"
          and any("not a whole number" in r
                  for r in fraction_plan["blocked_reasons"]))

    # ---- invalid profile / keyframe blocks the plan ------------
    bad_profile_plan = iv.build_execution_plan(
        project(output_profile={"aspect_ratio": "9:16",
                                "width": 1920, "height": 1080}),
        mixed_shots,
        authorization=auth_for_plan(
            project(output_profile={"aspect_ratio": "9:16",
                                    "width": 1920, "height": 1080}),
            mixed_shots, scope, generate_audio=False,
            identity_bindings={"s1": [good], "s2": [good]},
            workspace_root=delivery_root),
        generate_audio=False, identity_bindings={"s1": [good],
                                                 "s2": [good]},
        workspace_root=delivery_root)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-bad-profile-blocks",
          bad_profile_plan["status"] == "BLOCKED"
          and any("output profile" in r
                  for r in bad_profile_plan["blocked_reasons"]))
    landscape_sha = sha256_file(landscape_path)
    landscape_shot = shot("s1", "SC1", duration=6,
                          keyframe_file="keyframe-wide.png",
                          keyframe_sha=landscape_sha)
    landscape_plan = iv.build_execution_plan(
        project(), [landscape_shot],
        authorization=auth_for_plan(
            project(), [landscape_shot], scope,
            generate_audio=False, identity_bindings={"s1": [good]},
            workspace_root=tmpdir),
        generate_audio=False, identity_bindings={"s1": [good]},
        workspace_root=tmpdir)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-landscape-plan-blocks",
          landscape_plan["status"] == "BLOCKED"
          and any("does not conform to the output profile" in r
                  for r in landscape_plan["blocked_reasons"]),
          str(landscape_plan.get("blocked_reasons")))
    # The same landscape keyframe under a 16:9 profile is fine
    # — the mismatch is profile-relative, not absolute.
    landscape_ok_plan = iv.build_execution_plan(
        project(output_profile=LANDSCAPE_PROFILE),
        [landscape_shot],
        authorization=auth_for_plan(
            project(output_profile=LANDSCAPE_PROFILE),
            [landscape_shot], scope, generate_audio=False,
            identity_bindings={"s1": [good]},
            workspace_root=tmpdir),
        generate_audio=False, identity_bindings={"s1": [good]},
        workspace_root=tmpdir)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-landscape-16x9-ready",
          landscape_ok_plan["status"] == "READY"
          and landscape_ok_plan["generations"][0][
              "expected_width"] == 1920
          and landscape_ok_plan["generations"][0][
              "expected_height"] == 1080,
          str(landscape_ok_plan.get("blocked_reasons")))
    missing_file_shots = [shot("s1", "SC1", duration=6,
                               keyframe_file="nope.png",
                               keyframe_sha="0" * 64)]
    missing_file_plan = iv.build_execution_plan(
        project(), missing_file_shots,
        authorization=auth_for_plan(
            project(), missing_file_shots, scope,
            generate_audio=False, identity_bindings={"s1": [good]},
            workspace_root=delivery_root),
        generate_audio=False,
        identity_bindings={"s1": [good]},
        workspace_root=delivery_root)
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-keyframe-file-missing",
          missing_file_plan["status"] == "BLOCKED"
          and any("does not exist" in r
                  for r in missing_file_plan["blocked_reasons"]))
    # No workspace_root + a relative keyframe path: the file
    # check is skipped (documented) and the plan stays READY.
    no_root_plan = iv.build_execution_plan(
        project(), mixed_shots,
        authorization=auth_for_plan(
            project(), mixed_shots, scope, generate_audio=False,
            identity_bindings={"s1": [good], "s2": [good]}),
        generate_audio=False, identity_bindings={"s1": [good],
                                                 "s2": [good]})
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-no-root-skips-file",
          no_root_plan["status"] == "READY",
          str(no_root_plan.get("blocked_reasons")))

    # ---- invalid images cause ZERO adapter submissions ---------
    blocked_adapter = CountingMockAdapter(clips_by_shot={})
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-landscape-no-submit",
        lambda: iv.execute_i2v_plan(
            landscape_plan, adapter=blocked_adapter,
            delivery_root=tmpdir,
            ledger=iv.SubmissionLedger(),
            output_dir=output_dir, work_dir=tmpdir))
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-landscape-zero-submit",
          blocked_adapter.submit_calls == 0)
    range_adapter = CountingMockAdapter(clips_by_shot={})
    expect_error(
        "CF-P1-006-R2-PREFLIGHT-R1-MEDIA-range-no-submit",
        lambda: iv.execute_i2v_plan(
            range_plan, adapter=range_adapter,
            delivery_root=delivery_root,
            ledger=iv.SubmissionLedger(),
            output_dir=output_dir, work_dir=tmpdir))
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-range-zero-submit",
          range_adapter.submit_calls == 0)

    # ---- derive_project_counts: shared duration or None --------
    uniform = [shot(f"s{n}", f"SC{n}", duration=6)
               for n in range(1, 9)]
    uniform_counts = iv.derive_project_counts(
        project(), uniform, [])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-counts-uniform",
          uniform_counts["clip_duration_seconds"] == 6
          and uniform_counts["total_video_seconds"] == 48.0
          and uniform_counts["shots"] == 8)
    mixed_counts = iv.derive_project_counts(
        project(), mixed_shots, [])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-counts-mixed",
          mixed_counts["clip_duration_seconds"] is None
          and mixed_counts["total_video_seconds"] == 13.0)
    missing_counts = iv.derive_project_counts(
        project(),
        [shot("s1", "SC1", duration=6),
         shot("s2", "SC2", duration=None)], [])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-counts-missing",
          missing_counts["clip_duration_seconds"] is None
          and missing_counts["total_video_seconds"] == 6.0)
    empty_counts = iv.derive_project_counts(project(), [], [])
    check("CF-P1-006-R2-PREFLIGHT-R1-MEDIA-counts-empty",
          empty_counts["clip_duration_seconds"] is None
          and empty_counts["total_video_seconds"] == 0.0)

    print(f"\n{_checks[0]} checks, {len(failures)} failures")
    if failures:
        print("FAILURES: " + ", ".join(failures))
        return 1
    return 0


def main():
    return run_checks()


if __name__ == "__main__":
    sys.exit(main())
