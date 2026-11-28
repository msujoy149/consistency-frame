#!/usr/bin/env python3
"""Element-reference transmission contract tests
(CF-WO-P1-006-R2-PREFLIGHT-R1-ELEMENTS).

Correction F: the preflight report described character element
reference images as URLs, while the runtime sends them as
base64 data URIs. Resolution (i), established 2026-11-28 from
the official fal.ai API page for
fal-ai/kling-video/v3/pro/image-to-video
(https://fal.ai/models/fal-ai/kling-video/v3/pro/image-to-video/api),
Files section: "Some attributes in the API accept file URLs as
input. Whenever that's the case you can pass your own URL or a
Base64 data URI." The element image fields are file-URL
attributes of that endpoint, so data URIs ARE a supported
representation — the runtime keeps emitting them, and the
documentation is corrected to say data URIs consistently.

Covers: the elements payload emits base64 data URIs that
round-trip to the validated local files; the contract accepts
both supported representations (public URL, data URI) and
refuses anything else; the keyframe data-URI path is unchanged
and still validated; no error message on any elements/keyframe
failure path contains a data URI or a base64 blob.

FFmpeg/ffprobe are REQUIRED: when they are absent the suite
fails (exit 1) instead of skipping. All generated media lives
in tempfile dirs. No test here calls a paid provider: the
fal.ai adapter is never exercised here at all, and no live
request is made. No test generates a real character image:
fixture references are FFmpeg-generated frames.
"""

import base64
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
from runtime.provider_contracts import (  # noqa: E402
    FalVideoContract, validate_fal_video_elements)

PROJECT_ID = "p1006-r2-photorealistic-image-to-video"

failures = []
_checks = [0]


def check(name, cond, detail=""):
    _checks[0] += 1
    if cond:
        print(f"PASS {name}")
    else:
        print(f"FAIL {name} {detail}")
        failures.append(name)


def capture_error(label, fn):
    """Run fn; check it raises and return its message."""
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - message under test
        check(label, True)
        return str(exc)
    check(label, False, "operation succeeded instead of refusing")
    return ""


def check_no_leak(name, message, blob):
    """An error message carries no data URI and no base64 blob."""
    check(name,
          "data:" not in message and blob not in message,
          message[:200])


def run_ffmpeg(argv, label):
    proc = subprocess.run(argv, capture_output=True, text=True,
                          timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(
            f"{label} failed: {(proc.stderr or '').strip()[:400]}")
    return proc


def make_png(path, width=576, height=1024):
    run_ffmpeg(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                "-i", f"testsrc2=size={width}x{height}:duration=0.1",
                "-frames:v", "1", path], "fixture png")


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def ref_record(asset_id, path, sha, status="approved",
               permitted=True):
    return {"asset_id": asset_id, "path": path, "sha256": sha,
            "mime": "image/png", "status": status,
            "transmission_permitted": permitted}


def binding(character_id, frontal, additional):
    return {"character_id": character_id, "frontal": frontal,
            "additional": list(additional)}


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


def shot(shot_id="s1", scene_id="SC1", character_id="DEMO-CHAR-002",
         keyframe_file=None, keyframe_sha=None):
    entry = {"shot_id": shot_id, "scene_id": scene_id,
             "reference_ids": ["ref-nadia-front"],
             "visual": {"kind": "i2v-clip", "duration_seconds": 6},
             "keyframe": {"file": keyframe_file,
                          "sha256": keyframe_sha,
                          "status": "pending-generation-after-"
                          "script-approval" if keyframe_file is None
                          else "generated"},
             "motion_prompt": motion_prompt()}
    if character_id is not None:
        entry["character_id"] = character_id
    return entry


def run_checks():
    tmpdir = tempfile.mkdtemp(prefix="cf-p1006-r2-r1-elements-")
    try:
        return _run_checks(tmpdir)
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)


def _run_checks(tmpdir):
    # ---- fixture references ------------------------------------
    frontal_path = os.path.join(tmpdir, "ref-front.png")
    angle_paths = [os.path.join(tmpdir, f"ref-angle-{n}.png")
                   for n in (1, 2)]
    make_png(frontal_path)
    for path in angle_paths:
        make_png(path)
    frontal_sha = sha256_file(frontal_path)
    angle_shas = [sha256_file(p) for p in angle_paths]
    with open(frontal_path, "rb") as handle:
        frontal_bytes = handle.read()
    angle_bytes = []
    for path in angle_paths:
        with open(path, "rb") as handle:
            angle_bytes.append(handle.read())
    frontal_blob = base64.b64encode(frontal_bytes).decode("ascii")

    def good_binding():
        return binding(
            "DEMO-CHAR-002",
            ref_record("ref-nadia-front", frontal_path, frontal_sha),
            [ref_record(f"ref-nadia-angle-{n}", angle_paths[n - 1],
                        angle_shas[n - 1]) for n in (1, 2)])

    # ---- payload: data URIs, round-tripping to the files -------
    payload = iv.build_elements_payload([good_binding()])
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-payload-frontal-data-uri",
          len(payload) == 1
          and payload[0]["frontal_image_url"].startswith(
              "data:image/png;base64,"))
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-payload-references-data-uris",
          len(payload[0]["reference_image_urls"]) == 2
          and all(ref.startswith("data:image/png;base64,")
                  for ref in payload[0]["reference_image_urls"]))
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-payload-frontal-round-trip",
          base64.b64decode(
              payload[0]["frontal_image_url"].split(",", 1)[1])
          == frontal_bytes)
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-payload-references-round-trip",
          [base64.b64decode(ref.split(",", 1)[1])
           for ref in payload[0]["reference_image_urls"]]
          == angle_bytes)
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-payload-exact-shape",
          set(payload[0].keys()) == {
              "frontal_image_url", "reference_image_urls"})

    # ---- contract: both supported representations accepted -----
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-accepts-data-uri",
          validate_fal_video_elements(
              payload, "@Element1 lights the lantern.")
          == payload)
    url_element = {"frontal_image_url": "https://example.invalid/"
                   "front.png",
                   "reference_image_urls": [
                       "https://example.invalid/angle-1.png"]}
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-accepts-url",
          validate_fal_video_elements(
              [url_element], "@Element1 lights the lantern.")
          == [url_element])
    other_mime = {"frontal_image_url":
                  "data:image/jpeg;base64,/9j/",
                  "reference_image_urls": [
                      "data:image/webp;base64,UklGRg=="]}
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-accepts-jpeg-webp-data-uri",
          validate_fal_video_elements(
              [other_mime], "@Element1 lights the lantern.")
          == [other_mime])

    # ---- contract: unsupported representations refused ---------
    bare_path = os.path.join(tmpdir, "ref-front.png")
    message = capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-refuses-bare-path-frontal",
        lambda: validate_fal_video_elements(
            [{"frontal_image_url": bare_path,
              "reference_image_urls": [
                  "https://example.invalid/angle-1.png"]}],
            "@Element1 lights the lantern."))
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-refusal-echoes-no-path",
          bare_path not in message and "data:" not in message,
          message[:200])
    capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-refuses-bare-path-reference",
        lambda: validate_fal_video_elements(
            [{"frontal_image_url": "https://example.invalid/f.png",
              "reference_image_urls": [bare_path]}],
            "@Element1 lights the lantern."))
    capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-refuses-non-image-data-uri",
        lambda: validate_fal_video_elements(
            [{"frontal_image_url":
              "data:text/plain;base64,SGVsbG8=",
              "reference_image_urls": [
                  "https://example.invalid/angle-1.png"]}],
            "@Element1 lights the lantern."))
    capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-refuses-malformed-base64",
        lambda: validate_fal_video_elements(
            [{"frontal_image_url":
              "data:image/png;base64,!!!not-base64!!!",
              "reference_image_urls": [
                  "https://example.invalid/angle-1.png"]}],
            "@Element1 lights the lantern."))
    capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-refuses-empty-values",
        lambda: validate_fal_video_elements(
            [{"frontal_image_url": "",
              "reference_image_urls": []}],
            "@Element1 lights the lantern."))

    # ---- request: data-URI elements ride through, keyframe apart
    request = iv.build_i2v_request(
        iv.PROVIDER_ID, iv.MODEL_ID,
        prompt="Nadia (@Element1) lights the lantern. "
               + iv.TEXT_PROHIBITION_CLAUSE,
        start_image_url="data:image/png;base64,AAAA",
        duration_seconds=6, generate_audio=False,
        elements=payload)
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-request-carries-data-uri-elements",
          request["body"]["elements"] == payload
          and request["body"]["start_image_url"]
          == "data:image/png;base64,AAAA"
          and request["body"]["elements"][0]["frontal_image_url"]
          != request["body"]["start_image_url"])

    # ---- keyframe data-URI path: unchanged and still validated -
    validated = iv.validate_source_image(
        frontal_path, expected_sha256=frontal_sha)
    uri = iv.keyframe_data_uri(validated)
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-keyframe-data-uri-unchanged",
          uri == "data:image/png;base64," + frontal_blob
          and base64.b64decode(uri.split(",", 1)[1])
          == frontal_bytes)
    capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-keyframe-needs-validated-record",
        lambda: iv.keyframe_data_uri({}))
    message = capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-keyframe-wrong-sha-refused",
        lambda: iv.validate_source_image(
            frontal_path, expected_sha256="0" * 64))
    check_no_leak(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-keyframe-error-carries-no-blob",
        message, frontal_blob)

    # ---- shot level: character gets data-URI elements ----------
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-shot-character-gets-data-uri-elements",
          iv.build_shot_elements(shot("s1", "SC1"),
                                 {"s1": [good_binding()]}) == payload)
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-shot-no-character-no-elements",
          iv.build_shot_elements(
              shot("s9", "SC9", character_id=None),
              {"s9": [good_binding()]}) is None)

    # ---- no-leak: no error message carries a data URI or blob --
    pending = binding(
        "DEMO-CHAR-002",
        ref_record("ref-nadia-front", frontal_path, frontal_sha,
                   status="pending-generation-after-script-approval"),
        [ref_record("ref-nadia-angle-1", angle_paths[0],
                    angle_shas[0])])
    message = capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-pending-raises",
        lambda: iv.build_elements_payload([pending]))
    check_no_leak(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-pending-clean",
        message, frontal_blob)
    missing = binding(
        "DEMO-CHAR-002",
        ref_record("ref-missing", os.path.join(tmpdir, "nope.png"),
                   "0" * 64),
        [ref_record("ref-nadia-angle-1", angle_paths[0],
                    angle_shas[0])])
    message = capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-missing-file-raises",
        lambda: iv.build_elements_payload([missing]))
    check_no_leak(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-missing-file-clean",
        message, frontal_blob)
    wrong_sha = binding(
        "DEMO-CHAR-002",
        ref_record("ref-nadia-front", frontal_path, "0" * 64),
        [ref_record("ref-nadia-angle-1", angle_paths[0],
                    angle_shas[0])])
    message = capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-hash-mismatch-raises",
        lambda: iv.build_elements_payload([wrong_sha]))
    check_no_leak(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-hash-mismatch-clean",
        message, frontal_blob)
    unpermitted = binding(
        "DEMO-CHAR-002",
        ref_record("ref-nadia-front", frontal_path, frontal_sha,
                   permitted=False),
        [ref_record("ref-nadia-angle-1", angle_paths[0],
                    angle_shas[0])])
    message = capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-no-permission-raises",
        lambda: iv.build_elements_payload([unpermitted]))
    check_no_leak(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-no-permission-clean",
        message, frontal_blob)
    message = capture_error(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-shot-missing-binding-raises",
        lambda: iv.build_shot_elements(shot("s1", "SC1"), {}))
    check_no_leak(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-shot-missing-binding-clean",
        message, frontal_blob)

    # ---- plan: a pending binding blocks, with a clean reason ----
    keyframe_path = os.path.join(tmpdir, "keyframe-s1.png")
    make_png(keyframe_path, width=1152, height=2048)
    ready_sha = sha256_file(keyframe_path)
    ready_project = {"project_id": PROJECT_ID,
                     "script_status": "APPROVED",
                     "text_overlay_policy": iv.TEXT_OVERLAY_POLICY,
                     "voice_lines": [{"line_id": "l1"}]}
    plan = iv.build_execution_plan(
        ready_project,
        [shot("s1", "SC1", keyframe_file="keyframe-s1.png",
              keyframe_sha=ready_sha)],
        authorization=None, duration_seconds=6,
        generate_audio=False,
        identity_bindings={"s1": [pending]})
    reasons = " ".join(plan.get("blocked_reasons") or [])
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-plan-pending-binding-blocks",
          plan["status"] == "BLOCKED" and "identity" in reasons,
          reasons[:200])
    check_no_leak(
        "CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-leak-plan-reasons-clean",
        reasons, frontal_blob)

    # ---- the contract records the data-URI basis ---------------
    check("CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS-contract-docstring-records-basis",
          "data URI" in (validate_fal_video_elements.__doc__ or "")
          and "Files section" in
          (validate_fal_video_elements.__doc__ or "")
          and "data URI" in (FalVideoContract.__doc__ or ""))

    print(f"\n{_checks[0]} checks, {len(failures)} failures")
    if failures:
        print("FAILURES: " + ", ".join(failures))
        return 1
    return 0


def main():
    return run_checks()


if __name__ == "__main__":
    sys.exit(main())
