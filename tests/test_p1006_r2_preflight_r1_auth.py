#!/usr/bin/env python3
"""Monetary authorization + persistent retry limits
(CF-P1-006-R2-PREFLIGHT-R1-AUTH).

Correction A: the preflight authorization checked provider /
model / operation / scope / expiry / generation count but NOT
monetary limits. This suite proves the runtime now enforces
mandatory authorization fields (max_total_spend_usd,
max_retry_spend_usd, max_generated_seconds,
max_billable_attempts, plan_hash) with exact decimal
arithmetic, rejects a plan that exceeds its total or retry
budget BEFORE any provider submission, and refuses to reuse
an authorization for a materially changed plan.

Correction B: the ledger now counts EVERY billable provider
submission including retries, persistently. This suite proves
the per-shot retry ceiling (one retry = 2 attempts per key),
the total retry-cost ceiling, persistence across ledger
instances on the same store file (a simulated process
restart), and that uncertain submissions are never
resubmitted while a legitimate bounded retry succeeds and is
traceable as a separate attempt entry.

No test here calls a paid provider: every adapter is a
counting mock. All generated media lives in tempfile dirs.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.join(os.path.dirname(__file__), "..")
ROOT_ABS = os.path.abspath(ROOT)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
from runtime import image_to_video as iv  # noqa: E402

PROJECT_ID = "p1006-r2-photorealistic-image-to-video"
SUITE = "CF-P1-006-R2-PREFLIGHT-R1-AUTH"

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


def expect_code(label, fn, code):
    try:
        fn()
    except iv.ImageToVideoError as exc:
        check(label, exc.code == code,
              f"code was {exc.code!r}, expected {code!r}: {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 - wrong error type
        check(label, False,
              f"raised {type(exc).__name__}: {exc}")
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


def make_png(path, width=1152, height=2048):
    run_ffmpeg(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                "-i", f"testsrc2=size={width}x{height}:duration=0.1",
                "-frames:v", "1", path], "fixture png")


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def motion_prompt(**overrides):
    prompt = {
        "subject": "Nadia lights the round paper lantern",
        "face": "She looks down, blinking slowly, focused.",
        "body": "She leans slightly over the table, settled.",
        "hand_prop": "Both hands cup the flame and steady it.",
        "hair_cloth": "Her hair and shirt move in the breeze.",
        "environment": "The dawn sky brightens behind her.",
        "camera": "Steady medium shot, drifting in slowly.",
    }
    prompt.update(overrides)
    return prompt


def valid_auth(scope, max_generations=8, plan_hash="0" * 64,
               max_total_spend_usd=10.75, max_retry_spend_usd=10.75,
               max_generated_seconds=48, max_billable_attempts=16):
    return {"authorized_by": "test-user",
            "provider_id": iv.PROVIDER_ID,
            "model": iv.MODEL_ID,
            "operation": iv.OPERATION,
            "max_generations": max_generations,
            "max_total_spend_usd": max_total_spend_usd,
            "max_retry_spend_usd": max_retry_spend_usd,
            "max_generated_seconds": max_generated_seconds,
            "max_billable_attempts": max_billable_attempts,
            "plan_hash": plan_hash,
            "scope": list(scope)}


def planned_kwargs(plan_hash="0" * 64, total=1.0, reserve=1.0,
                   seconds=6, attempts=2):
    return {"plan_hash": plan_hash,
            "planned_total_cost_usd": total,
            "retry_reserve_usd": reserve,
            "planned_generated_seconds": seconds,
            "planned_billable_attempts": attempts}


def auth_for_plan(project, shots, scope, *, max_generations,
                  **plan_kwargs):
    """Authorization whose plan_hash matches the plan built
    from these inputs (draft-plan hash; generations never
    depend on the authorization)."""
    draft = iv.build_execution_plan(
        project, shots, authorization=None, **plan_kwargs)
    return valid_auth(scope, max_generations=max_generations,
                      plan_hash=draft["plan_hash"])


def shot(shot_id="s1", scene_id="SC1", keyframe_file=None,
         keyframe_sha=None, **prompt_overrides):
    return {"shot_id": shot_id, "scene_id": scene_id,
            "reference_ids": ["ref-nadia-front"],
            "visual": {"kind": "i2v-clip", "duration_seconds": 6},
            "keyframe": {"file": keyframe_file,
                         "sha256": keyframe_sha,
                         "status": "generated"},
            "motion_prompt": motion_prompt(**prompt_overrides)}


class CountingMockAdapter:
    """Counting mock adapter: never touches a network. Each
    submit returns a distinct job id; fail modes replay a
    provider failure (with a job id, so the failure is a
    recorded, retryable attempt) or an uncertain outcome."""

    def __init__(self, *, fail_first=False, fail_always=False,
                 uncertain=False):
        self.fail_first = fail_first
        self.fail_always = fail_always
        self.uncertain = uncertain
        self.submit_calls = 0

    def submit(self, request, context):
        self.submit_calls += 1
        job_id = f"mock-job-{self.submit_calls:03d}"
        if self.uncertain:
            raise iv.ImageToVideoError(
                "mock provider outcome unknown",
                code="submission-uncertain")
        if self.fail_always or (
                self.fail_first and self.submit_calls == 1):
            return {"provider_job_id": job_id, "completed": False,
                    "output": None,
                    "failure": {"message": "mock provider failure"}}
        return {"provider_job_id": job_id, "completed": True,
                "output": None, "failure": None}


def run_checks():
    tmpdir = tempfile.mkdtemp(prefix="cf-p1006-r2-r1-auth-")
    try:
        return _run_checks(tmpdir)
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)


def _run_checks(tmpdir):
    delivery_root = os.path.join(tmpdir, "delivery")
    os.makedirs(delivery_root)
    keyframe_path = os.path.join(delivery_root, "keyframe-s1.png")
    make_png(keyframe_path)
    ready_sha = sha256_file(keyframe_path)
    ready_shot = shot("s1", "SC1", keyframe_file="keyframe-s1.png",
                      keyframe_sha=ready_sha)
    ready_project = {"project_id": PROJECT_ID,
                     "script_status": "APPROVED",
                     "text_overlay_policy": iv.TEXT_OVERLAY_POLICY,
                     "voice_lines": [{"line_id": "l1"}]}
    scope = ["ref-nadia-front"]
    request = {"contract_request": {"mock": True}}
    context = {"execution_id": "mock-exec-1"}

    # Direct helper calls are not a production execution path. Only the
    # executor may submit after it has independently revalidated the full
    # plan and authorization snapshot.
    direct_adapter = CountingMockAdapter()
    expect_code(f"{SUITE}-direct-submit-entrypoint-disabled",
                lambda: iv.submit_i2v_generation(
                    direct_adapter, request, context,
                    ledger=iv.SubmissionLedger(), key="direct-bypass"),
                "authorization-denied")
    check(f"{SUITE}-direct-submit-no-adapter-call",
          direct_adapter.submit_calls == 0)

    # ---- (1) authorization without monetary limits rejected --
    no_money = {"authorized_by": "test-user",
                "provider_id": iv.PROVIDER_ID,
                "model": iv.MODEL_ID,
                "operation": iv.OPERATION,
                "max_generations": 8,
                "scope": list(scope)}
    errors = iv.validate_authorization(
        no_money, provider_id=iv.PROVIDER_ID, model=iv.MODEL_ID,
        operation=iv.OPERATION, required_generations=1,
        scope_asset_ids=scope, **planned_kwargs())
    joined = " ".join(errors)
    check(f"{SUITE}-no-monetary-limits-rejected",
          errors != []
          and "max_total_spend_usd" in joined
          and "max_retry_spend_usd" in joined
          and "max_generated_seconds" in joined
          and "max_billable_attempts" in joined
          and "plan_hash" in joined, joined)
    for field, bad in (
            ("max_total_spend_usd", -1),
            ("max_total_spend_usd", "not-a-number"),
            ("max_total_spend_usd", float("nan")),
            ("max_total_spend_usd", float("inf")),
            ("max_total_spend_usd", True),
            ("max_retry_spend_usd", -0.01),
            ("max_generated_seconds", -6),
            ("max_billable_attempts", -1),
            ("max_billable_attempts", 1.5),
            ("max_billable_attempts", True)):
        bad_auth = valid_auth(scope, **{field: bad})
        bad_errors = iv.validate_authorization(
            bad_auth, provider_id=iv.PROVIDER_ID,
            model=iv.MODEL_ID, operation=iv.OPERATION,
            required_generations=1, scope_asset_ids=scope,
            **planned_kwargs())
        check(f"{SUITE}-bad-limit-{field}-{bad!r}-rejected",
              bad_errors != []
              and field in " ".join(bad_errors),
              " ".join(bad_errors))
    missing_hash = valid_auth(scope)
    del missing_hash["plan_hash"]
    check(f"{SUITE}-missing-plan-hash-rejected",
          "plan_hash" in " ".join(iv.validate_authorization(
              missing_hash, provider_id=iv.PROVIDER_ID,
              model=iv.MODEL_ID, operation=iv.OPERATION,
              required_generations=1, scope_asset_ids=scope,
              **planned_kwargs())))
    check(f"{SUITE}-missing-planned-values-rejected",
          "planned_total_cost_usd" in " ".join(
              iv.validate_authorization(
                  valid_auth(scope), provider_id=iv.PROVIDER_ID,
                  model=iv.MODEL_ID, operation=iv.OPERATION,
                  required_generations=1,
                  scope_asset_ids=scope)),
          "planned values were silently assumed")
    # Decimal arithmetic is exact: a string limit is accepted
    # and 0.1 + 0.2 style float error cannot slip a cent past.
    string_auth = valid_auth(scope, max_total_spend_usd="10.75")
    check(f"{SUITE}-string-money-accepted",
          iv.validate_authorization(
              string_auth, provider_id=iv.PROVIDER_ID,
              model=iv.MODEL_ID, operation=iv.OPERATION,
              required_generations=1, scope_asset_ids=scope,
              **planned_kwargs()) == [])

    # ---- (5) a plan within all authorized limits passes -----
    # (Checked here first so the passing plan is available to
    # the budget and hash tests below.)
    ready_auth = auth_for_plan(
        ready_project, [ready_shot], scope, max_generations=1,
        generate_audio=False)
    ready_plan = iv.build_execution_plan(
        ready_project, [ready_shot], authorization=ready_auth,
        generate_audio=False)
    check(f"{SUITE}-plan-within-limits-ready",
          ready_plan["status"] == "READY"
          and ready_plan["estimated_cost_usd"] == 0.672
          and ready_plan["retry_reserve_usd"] == 0.672
          and ready_plan["worst_case_cost_usd"] == 1.344
          and ready_plan["planned_billable_attempts"] == 2
          and ready_plan["total_seconds"] == 6.0
          and len(ready_plan["plan_hash"]) == 64,
          str(ready_plan.get("blocked_reasons")))
    check(f"{SUITE}-plan-hash-deterministic",
          ready_plan["plan_hash"]
          == iv.compute_plan_hash(
              PROJECT_ID, iv.PROVIDER_ID, iv.MODEL_ID,
              iv.OPERATION, ready_plan["generations"],
              output_profile=ready_plan["output_profile"],
              scope_asset_ids=ready_plan["scope_asset_ids"])
          and ready_plan["plan_hash"]
          == iv.build_execution_plan(
              ready_project, [ready_shot],
              authorization=ready_auth,
              generate_audio=False)["plan_hash"])
    direct_errors = iv.validate_authorization(
        ready_auth, provider_id=iv.PROVIDER_ID,
        model=iv.MODEL_ID, operation=iv.OPERATION,
        required_generations=1, scope_asset_ids=scope,
        plan_hash=ready_plan["plan_hash"],
        planned_total_cost_usd=ready_plan["estimated_cost_usd"],
        retry_reserve_usd=ready_plan["retry_reserve_usd"],
        planned_generated_seconds=ready_plan["total_seconds"],
        planned_billable_attempts=(
            ready_plan["planned_billable_attempts"]))
    check(f"{SUITE}-authorization-within-limits-passes",
          direct_errors == [], str(direct_errors))

    # ---- (2) plan over the total budget: zero submissions ----
    over_auth = auth_for_plan(
        ready_project, [ready_shot], scope, max_generations=1,
        generate_audio=False)
    over_auth["max_total_spend_usd"] = 0.50
    over_plan = iv.build_execution_plan(
        ready_project, [ready_shot], authorization=over_auth,
        generate_audio=False)
    check(f"{SUITE}-over-total-budget-blocked",
          over_plan["status"] == "BLOCKED"
          and any("max_total_spend_usd" in r
                  or "planned initial cost" in r
                  for r in over_plan["blocked_reasons"]),
          str(over_plan.get("blocked_reasons")))
    counting = CountingMockAdapter()
    expect_error(
        f"{SUITE}-over-total-budget-execute-refused",
        lambda: iv.execute_i2v_plan(
            over_plan, adapter=counting,
            delivery_root=delivery_root,
            ledger=iv.SubmissionLedger(),
            output_dir=tmpdir, work_dir=tmpdir))
    check(f"{SUITE}-over-total-budget-zero-submissions",
          counting.submit_calls == 0,
          f"submit_calls={counting.submit_calls}")
    # The retry budget alone also blocks the plan.
    over_retry_auth = auth_for_plan(
        ready_project, [ready_shot], scope, max_generations=1,
        generate_audio=False)
    over_retry_auth["max_retry_spend_usd"] = 0.50
    over_retry_plan = iv.build_execution_plan(
        ready_project, [ready_shot],
        authorization=over_retry_auth, generate_audio=False)
    check(f"{SUITE}-over-retry-budget-plan-blocked",
          over_retry_plan["status"] == "BLOCKED"
          and any("max_retry_spend_usd" in r
                  or "retry reserve" in r
                  for r in over_retry_plan["blocked_reasons"]),
          str(over_retry_plan.get("blocked_reasons")))
    # Seconds and attempt ceilings block the plan too.
    over_seconds_auth = auth_for_plan(
        ready_project, [ready_shot], scope, max_generations=1,
        generate_audio=False)
    over_seconds_auth["max_generated_seconds"] = 5
    check(f"{SUITE}-over-seconds-plan-blocked",
          iv.build_execution_plan(
              ready_project, [ready_shot],
              authorization=over_seconds_auth,
              generate_audio=False)["status"] == "BLOCKED")
    over_attempts_auth = auth_for_plan(
        ready_project, [ready_shot], scope, max_generations=1,
        generate_audio=False)
    over_attempts_auth["max_billable_attempts"] = 1
    check(f"{SUITE}-over-attempts-plan-blocked",
          iv.build_execution_plan(
              ready_project, [ready_shot],
              authorization=over_attempts_auth,
              generate_audio=False)["status"] == "BLOCKED")

    # ---- (3) a retry over its retry budget is rejected ------
    ledger = iv.SubmissionLedger()
    fail_first = CountingMockAdapter(fail_first=True)
    key = "r1-auth-key-retry-budget"
    expect_error(f"{SUITE}-retry-budget-first-attempt-fails",
                 lambda: iv._submit_i2v_generation(
                     fail_first, request, context, ledger=ledger,
                     key=key, attempt_cost_usd=1.344,
                     max_retry_spend_usd=1.00))
    check(f"{SUITE}-retry-budget-first-attempt-counted",
          ledger.attempt_count(key) == 1
          and fail_first.submit_calls == 1)
    expect_code(
        f"{SUITE}-retry-over-budget-refused",
        lambda: iv._submit_i2v_generation(
            fail_first, request, context, ledger=ledger, key=key,
            attempt_cost_usd=1.344, max_retry_spend_usd=1.00),
        "retry-budget-exceeded")
    check(f"{SUITE}-retry-over-budget-no-second-submit",
          fail_first.submit_calls == 1,
          f"submit_calls={fail_first.submit_calls}")

    # ---- (4) a changed plan cannot reuse an old auth --------
    changed_shot = shot(
        "s1", "SC1", keyframe_file="keyframe-s1.png",
        keyframe_sha=ready_sha,
        subject="Nadia crosses the river by lantern light")
    changed_plan = iv.build_execution_plan(
        ready_project, [changed_shot], authorization=ready_auth,
        generate_audio=False)
    check(f"{SUITE}-changed-plan-hash-differs",
          changed_plan["plan_hash"] != ready_plan["plan_hash"])
    check(f"{SUITE}-changed-plan-reuse-refused",
          changed_plan["status"] == "BLOCKED"
          and any("plan_hash" in r
                  for r in changed_plan["blocked_reasons"]),
          str(changed_plan.get("blocked_reasons")))
    # The same authorization still passes the unchanged plan
    # (the refusal is the hash, not the authorization itself).
    check(f"{SUITE}-unchanged-plan-reuse-passes",
          iv.build_execution_plan(
              ready_project, [ready_shot],
              authorization=ready_auth,
              generate_audio=False)["status"] == "READY")

    # ---- executor-level anti-tampering regression -------------
    secure_project = dict(ready_project)
    secure_project["output_profile"] = {
        "width": 1080, "height": 1920, "aspect_ratio": "9:16"}
    secure_auth = auth_for_plan(
        secure_project, [ready_shot], scope, max_generations=1,
        generate_audio=False)
    secure_plan = iv.build_execution_plan(
        secure_project, [ready_shot], authorization=secure_auth,
        generate_audio=False, workspace_root=delivery_root)
    check(f"{SUITE}-executor-secure-baseline-ready",
          secure_plan["status"] == "READY"
          and secure_plan["output_profile"]["aspect_ratio"] == "9:16",
          str(secure_plan.get("blocked_reasons")))

    def reject_tampered_plan(label, mutate):
        tampered = json.loads(json.dumps(secure_plan))
        mutate(tampered)
        adapter = CountingMockAdapter()
        expect_code(
            f"{SUITE}-{label}-rejected-before-submit",
            lambda: iv.execute_i2v_plan(
                tampered, authorization=secure_auth, adapter=adapter,
                delivery_root=delivery_root,
                ledger=iv.SubmissionLedger(
                    os.path.join(tmpdir, f"{label}.ledger.json")),
                output_dir=tmpdir, work_dir=tmpdir),
            "authorization-denied")
        check(f"{SUITE}-{label}-zero-provider-calls",
              adapter.submit_calls == 0,
              f"submit_calls={adapter.submit_calls}")

    reject_tampered_plan(
        "executor-prompt-mutated",
        lambda plan: plan["generations"][0].__setitem__(
            "prompt", plan["generations"][0]["prompt"] + " altered"))
    reject_tampered_plan(
        "executor-one-thousand-dollar-shot",
        lambda plan: (
            plan["generations"][0].__setitem__("estimated_cost_usd", 1000.0),
            plan.__setitem__("estimated_cost_usd", 1000.0),
            plan.__setitem__("worst_case_cost_usd", 2000.0)))
    reject_tampered_plan(
        "executor-output-profile-mutated",
        lambda plan: plan.__setitem__("output_profile", {
            "width": 1920, "height": 1080, "aspect_ratio": "16:9"}))
    reject_tampered_plan(
        "executor-copied-limit-mutated",
        lambda plan: plan.__setitem__(
            "authorized_max_total_spend_usd", "999999.00"))
    # A different character-element image changes the canonical request
    # identity even when all other shot fields are unchanged.
    generation_a = dict(secure_plan["generations"][0],
                        uses_elements=True, elements=[{
                            "frontal_image_url": "data:image/png;base64,AAAA",
                            "reference_image_urls": []}])
    generation_b = dict(generation_a, elements=[{
        "frontal_image_url": "data:image/png;base64,AQID",
        "reference_image_urls": []}])
    hash_a = iv.compute_plan_hash(
        secure_plan["project_id"], secure_plan["provider_id"],
        secure_plan["model"], secure_plan["operation"],
        [generation_a], output_profile=secure_plan["output_profile"],
        scope_asset_ids=secure_plan["scope_asset_ids"])
    hash_b = iv.compute_plan_hash(
        secure_plan["project_id"], secure_plan["provider_id"],
        secure_plan["model"], secure_plan["operation"],
        [generation_b], output_profile=secure_plan["output_profile"],
        scope_asset_ids=secure_plan["scope_asset_ids"])
    check(f"{SUITE}-executor-elements-content-hashed", hash_a != hash_b)

    # ---- (6) repeated failed attempts are bounded -----------
    fail_ledger = iv.SubmissionLedger()
    fail_always = CountingMockAdapter(fail_always=True)
    fail_key = "r1-auth-key-fail-always"
    expect_error(f"{SUITE}-bounded-first-failure",
                 lambda: iv._submit_i2v_generation(
                     fail_always, request, context,
                     ledger=fail_ledger, key=fail_key,
                     attempt_cost_usd=1.344,
                     max_retry_spend_usd=10.75))
    expect_error(f"{SUITE}-bounded-first-retry-fails",
                 lambda: iv._submit_i2v_generation(
                     fail_always, request, context,
                     ledger=fail_ledger, key=fail_key,
                     attempt_cost_usd=1.344,
                     max_retry_spend_usd=10.75))
    check(f"{SUITE}-bounded-two-attempts-recorded",
          fail_ledger.attempt_count(fail_key) == 2
          and fail_always.submit_calls == 2)
    expect_code(
        f"{SUITE}-bounded-second-retry-refused",
        lambda: iv._submit_i2v_generation(
            fail_always, request, context, ledger=fail_ledger,
            key=fail_key, attempt_cost_usd=1.344,
            max_retry_spend_usd=10.75),
        "retry-limit-exceeded")
    check(f"{SUITE}-bounded-no-third-submit",
          fail_always.submit_calls == 2,
          f"submit_calls={fail_always.submit_calls}")

    # ---- (7) ledger reuse across instances (restart) --------
    store_path = os.path.join(tmpdir, "ledger.json")
    ledger_a = iv.SubmissionLedger(store_path=store_path)
    restart_adapter = CountingMockAdapter(fail_first=True)
    restart_key = "r1-auth-key-restart"
    expect_error(f"{SUITE}-restart-first-attempt-fails",
                 lambda: iv._submit_i2v_generation(
                     restart_adapter, request, context,
                     ledger=ledger_a, key=restart_key,
                     attempt_cost_usd=1.344,
                     max_retry_spend_usd=10.75))
    check(f"{SUITE}-restart-store-file-written",
          os.path.isfile(store_path))
    ledger_b = iv.SubmissionLedger(store_path=store_path)
    check(f"{SUITE}-restart-attempt-count-preserved",
          ledger_b.attempt_count(restart_key) == 1
          and len(ledger_b.attempts(restart_key)) == 1
          and ledger_b.attempts(restart_key)[0]["status"]
          == "failed"
          and ledger_b.attempts(restart_key)[0]["attempt"] == 1,
          str(ledger_b.attempts(restart_key)))
    # The retry after the restart is attempt 2, not a fresh
    # attempt 1 — and it succeeds.
    second = iv._submit_i2v_generation(
        restart_adapter, request, context, ledger=ledger_b,
        key=restart_key, attempt_cost_usd=1.344,
        max_retry_spend_usd=10.75)
    check(f"{SUITE}-restart-retry-is-attempt-two",
          second["attempt_number"] == 2
          and second.get("reused") is False
          and restart_adapter.submit_calls == 2)
    ledger_c = iv.SubmissionLedger(store_path=store_path)
    check(f"{SUITE}-restart-both-attempts-preserved",
          ledger_c.attempt_count(restart_key) == 2
          and [a["attempt"]
               for a in ledger_c.attempts(restart_key)] == [1, 2]
          and [a["status"]
               for a in ledger_c.attempts(restart_key)]
          == ["failed", "done"],
          str(ledger_c.attempts(restart_key)))
    # A legacy entry (no attempts list) migrates to one
    # attempt instead of resetting the count.
    legacy_path = os.path.join(tmpdir, "legacy-ledger.json")
    with open(legacy_path, "w", encoding="utf-8") as handle:
        json.dump({"legacy-key": {"job_id": "old-job-1",
                                  "status": "failed"}},
                  handle)
    legacy_ledger = iv.SubmissionLedger(store_path=legacy_path)
    check(f"{SUITE}-legacy-entry-migrates-to-one-attempt",
          legacy_ledger.attempt_count("legacy-key") == 1)

    # ---- (8) attempt-limit exhaustion ------------------------
    limit_ledger = iv.SubmissionLedger()
    limit_adapter = CountingMockAdapter(fail_always=True)
    limit_key = "r1-auth-key-limit-one"
    expect_error(f"{SUITE}-limit-one-first-failure",
                 lambda: iv._submit_i2v_generation(
                     limit_adapter, request, context,
                     ledger=limit_ledger, key=limit_key,
                     attempt_cost_usd=1.344,
                     max_retry_spend_usd=10.75,
                     max_attempts_per_key=1))
    expect_code(
        f"{SUITE}-limit-one-retry-refused",
        lambda: iv._submit_i2v_generation(
            limit_adapter, request, context,
            ledger=limit_ledger, key=limit_key,
            attempt_cost_usd=1.344,
            max_retry_spend_usd=10.75,
            max_attempts_per_key=1),
        "retry-limit-exceeded")
    check(f"{SUITE}-limit-one-no-second-submit",
          limit_adapter.submit_calls == 1)

    # ---- (9) retry-budget exhaustion -------------------------
    budget_ledger = iv.SubmissionLedger()
    budget_adapter = CountingMockAdapter(fail_first=True)
    budget_key = "r1-auth-key-budget"
    expect_error(f"{SUITE}-budget-first-attempt-fails",
                 lambda: iv._submit_i2v_generation(
                     budget_adapter, request, context,
                     ledger=budget_ledger, key=budget_key,
                     attempt_cost_usd=1.344,
                     max_retry_spend_usd=10.75))
    # A retry exactly at the budget is allowed (only an
    # excess is refused): 1.344 of retry spend against a
    # 1.344 budget succeeds.
    retry_ok = iv._submit_i2v_generation(
        budget_adapter, request, context, ledger=budget_ledger,
        key=budget_key, attempt_cost_usd=1.344,
        max_retry_spend_usd=1.344)
    check(f"{SUITE}-budget-retry-at-limit-allowed",
          retry_ok["attempt_number"] == 2
          and budget_adapter.submit_calls == 2)
    check(f"{SUITE}-budget-retry-spend-tracked",
          str(budget_ledger.retry_spend_usd(budget_key)) == "1.344"
          and str(budget_ledger.retry_spend_usd()) == "1.344",
          str(budget_ledger.retry_spend_usd()))
    # A second key's retry would push plan-wide retry spend
    # to 2.688, over the same 1.344 budget — refused. (A
    # separate fail-always adapter: the first key's adapter
    # only fails its very first call.)
    budget_key2 = "r1-auth-key-budget-2"
    budget_adapter2 = CountingMockAdapter(fail_always=True)
    expect_error(f"{SUITE}-budget-second-key-first-fails",
                 lambda: iv._submit_i2v_generation(
                     budget_adapter2, request, context,
                     ledger=budget_ledger, key=budget_key2,
                     attempt_cost_usd=1.344,
                     max_retry_spend_usd=1.344))
    expect_code(
        f"{SUITE}-budget-plan-wide-exhaustion-refused",
        lambda: iv._submit_i2v_generation(
            budget_adapter2, request, context,
            ledger=budget_ledger, key=budget_key2,
            attempt_cost_usd=1.344,
            max_retry_spend_usd=1.344),
        "retry-budget-exceeded")
    check(f"{SUITE}-budget-exhaustion-no-submit",
          budget_adapter2.submit_calls == 1,
          f"submit_calls={budget_adapter2.submit_calls}")

    # ---- (10) uncertain submissions never resubmit -----------
    uncertain_ledger = iv.SubmissionLedger()
    uncertain_adapter = CountingMockAdapter(uncertain=True)
    uncertain_key = "r1-auth-key-uncertain"
    expect_code(
        f"{SUITE}-uncertain-first-raises",
        lambda: iv._submit_i2v_generation(
            uncertain_adapter, request, context,
            ledger=uncertain_ledger, key=uncertain_key,
            attempt_cost_usd=1.344,
            max_retry_spend_usd=10.75),
        "submission-uncertain")
    check(f"{SUITE}-uncertain-recorded",
          uncertain_ledger.is_uncertain(uncertain_key) is True)
    expect_code(
        f"{SUITE}-uncertain-never-resubmitted",
        lambda: iv._submit_i2v_generation(
            uncertain_adapter, request, context,
            ledger=uncertain_ledger, key=uncertain_key,
            attempt_cost_usd=1.344,
            max_retry_spend_usd=10.75),
        "submission-uncertain")
    check(f"{SUITE}-uncertain-no-second-submit",
          uncertain_adapter.submit_calls == 1,
          f"submit_calls={uncertain_adapter.submit_calls}")
    # The same refusal holds after a restart on the same
    # store file.
    uncertain_store = os.path.join(tmpdir, "uncertain.json")
    store_ledger = iv.SubmissionLedger(
        store_path=uncertain_store)
    store_adapter = CountingMockAdapter(uncertain=True)
    store_key = "r1-auth-key-uncertain-store"
    expect_code(
        f"{SUITE}-uncertain-store-first-raises",
        lambda: iv._submit_i2v_generation(
            store_adapter, request, context,
            ledger=store_ledger, key=store_key,
            attempt_cost_usd=1.344,
            max_retry_spend_usd=10.75),
        "submission-uncertain")
    reopened = iv.SubmissionLedger(store_path=uncertain_store)
    check(f"{SUITE}-uncertain-persists-across-restart",
          reopened.is_uncertain(store_key) is True)
    expect_code(
        f"{SUITE}-uncertain-restart-never-resubmitted",
        lambda: iv._submit_i2v_generation(
            store_adapter, request, context,
            ledger=reopened, key=store_key,
            attempt_cost_usd=1.344,
            max_retry_spend_usd=10.75),
        "submission-uncertain")
    check(f"{SUITE}-uncertain-restart-no-submit",
          store_adapter.submit_calls == 1)

    # ---- (11) successful bounded retry -----------------------
    retry_ledger = iv.SubmissionLedger()
    retry_adapter = CountingMockAdapter(fail_first=True)
    retry_key = "r1-auth-key-bounded-retry"
    expect_error(f"{SUITE}-bounded-retry-first-fails",
                 lambda: iv._submit_i2v_generation(
                     retry_adapter, request, context,
                     ledger=retry_ledger, key=retry_key,
                     attempt_cost_usd=1.344,
                     max_retry_spend_usd=10.75))
    retry_result = iv._submit_i2v_generation(
        retry_adapter, request, context, ledger=retry_ledger,
        key=retry_key, attempt_cost_usd=1.344,
        max_retry_spend_usd=10.75)
    attempts = retry_ledger.attempts(retry_key)
    check(f"{SUITE}-bounded-retry-succeeds",
          retry_result["job_id"] == "mock-job-002"
          and retry_result.get("reused") is False
          and retry_result["attempt_number"] == 2
          and retry_adapter.submit_calls == 2)
    check(f"{SUITE}-bounded-retry-ledger-shows-both",
          len(attempts) == 2
          and [a["attempt"] for a in attempts] == [1, 2]
          and [a["status"] for a in attempts]
          == ["failed", "done"]
          and [a["job_id"] for a in attempts]
          == ["mock-job-001", "mock-job-002"]
          and [a["cost_usd"] for a in attempts]
          == ["1.344", "1.344"]
          and all(a["timestamp"] for a in attempts),
          str(attempts))
    check(f"{SUITE}-bounded-retry-total-cost-tracked",
          retry_ledger.lookup(retry_key)["total_cost_usd"]
          == "2.688"
          and retry_ledger.lookup(retry_key)["retry_cost_usd"]
          == "1.344")
    # A successful key reuses its recorded job without a new
    # billable attempt.
    reused = iv._submit_i2v_generation(
        retry_adapter, request, context, ledger=retry_ledger,
        key=retry_key, attempt_cost_usd=1.344,
        max_retry_spend_usd=10.75)
    check(f"{SUITE}-bounded-retry-success-reused",
          reused.get("reused") is True
          and reused["job_id"] == "mock-job-002"
          and retry_adapter.submit_calls == 2
          and retry_ledger.attempt_count(retry_key) == 2)

    # ---- plan totals for the full 8-shot shape ---------------
    eight_shots = [shot(f"s{n}", f"SC{n}",
                        keyframe_file="keyframe-s1.png",
                        keyframe_sha=ready_sha)
                   for n in range(1, 9)]
    eight_auth = auth_for_plan(
        ready_project, eight_shots, scope, max_generations=8,
        generate_audio=False)
    eight_plan = iv.build_execution_plan(
        ready_project, eight_shots, authorization=eight_auth,
        generate_audio=False)
    check(f"{SUITE}-eight-shot-plan-totals",
          eight_plan["status"] == "READY"
          and eight_plan["estimated_cost_usd"] == 5.376
          and eight_plan["retry_reserve_usd"] == 5.376
          and eight_plan["worst_case_cost_usd"] == 10.752
          and eight_plan["total_seconds"] == 48.0
          and eight_plan["planned_billable_attempts"] == 16,
          str(eight_plan.get("blocked_reasons"))
          + str(eight_plan.get("estimated_cost_usd")))

    # Cross-instance concurrent reservation: exactly one caller may
    # reserve a shot attempt, and a crash/restart sees the reservation
    # as uncertain rather than submitting it again.
    concurrent_path = os.path.join(tmpdir, "concurrent-ledger.json")
    concurrent_a = iv.SubmissionLedger(concurrent_path)
    concurrent_b = iv.SubmissionLedger(concurrent_path)
    barrier = threading.Barrier(2)
    outcomes = []
    outcome_lock = threading.Lock()

    def reserve_concurrently(ledger):
        barrier.wait(timeout=5)
        try:
            value = ledger.reserve_attempt(
                "shot-concurrent", "1.344",
                plan_keys=["shot-concurrent"],
                max_total_spend_usd="2.688",
                max_retry_spend_usd="1.344",
                max_billable_attempts=2)
            result = ("reserved", value.get("attempt_number"))
        except iv.ImageToVideoError as exc:
            result = (exc.code, None)
        with outcome_lock:
            outcomes.append(result)

    threads = [threading.Thread(target=reserve_concurrently, args=(ledger,))
               for ledger in (concurrent_a, concurrent_b)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    check(f"{SUITE}-concurrent-reservation-one-winner",
          len(outcomes) == 2
          and sum(1 for outcome in outcomes if outcome[0] == "reserved") == 1
          and sum(1 for outcome in outcomes if outcome[0] == "submission-uncertain") == 1,
          str(outcomes))
    restarted_concurrent = iv.SubmissionLedger(concurrent_path)
    check(f"{SUITE}-reserved-attempt-persists-across-restart",
          restarted_concurrent.is_uncertain("shot-concurrent")
          and restarted_concurrent.attempt_count("shot-concurrent") == 1)
    expect_error(f"{SUITE}-reserved-after-restart-fails-closed",
                 lambda: restarted_concurrent.reserve_attempt(
                     "shot-concurrent", "1.344",
                     plan_keys=["shot-concurrent"],
                     max_total_spend_usd="2.688",
                     max_retry_spend_usd="1.344",
                     max_billable_attempts=2))

    print(f"\n{_checks[0]} checks, {len(failures)} failures")
    if failures:
        print("FAILURES: " + ", ".join(failures))
        return 1
    return 0


def main():
    return run_checks()


if __name__ == "__main__":
    sys.exit(main())
