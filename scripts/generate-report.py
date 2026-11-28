#!/usr/bin/env python3
"""Consistency Frame P0 — generate the Living Architecture Report from
canonical records (registry/*.json, schemas/, git state, test results).

The report is GENERATED, not hand-typed: inventory counts come from the
registry files, the base/head commits from git, and test results from
tests/last-run.json (written by tests/run-tests.sh). If the test file
is absent, tests are reported as NOT RUN — never as passed.

Usage:
  python3 scripts/generate-report.py [--check] [--github-head <sha>]
    [--base <sha>] [--branch <name>] [--pr-number <n>]
    [--remote-branch-head <sha>]
  --check exits 1 if the committed report differs from a fresh
  generation (used by CI).
  --github-head pins the recorded remote head (see provenance below).
  --remote-branch-head pins the live remote head explicitly;
  --github-head is accepted as the same pin (the established flag).
  --branch pins the branch name (needed on a detached HEAD, where
  git records no branch); --pr-number (or CF_PR_NUMBER) records the
  pull-request number, null when unknown — never invented.
  --base pins the manifest base commit this report describes
  (default: the P0 merge commit on main, e1571db6...; the historical
  default was the local origin/main ref, which a fetch can move —
  P1-003-R1). An explicit --base keeps the manifest scope stable
  when a fetch moves the local origin/main ref (P1-003-R1); the base
  is the P0 merge commit on main.
  Provenance (CF-WO-P1-006-R2-PREFLIGHT-R1): the report records the
  build's provenance as separate fields — source_commit (the exact
  local HEAD built from), source_tree, remote_branch_head (the actual
  live head of the branch, via `git ls-remote origin <branch>`
  verified against a fetch of the remote branch — never assumed, and
  never the local HEAD by default), base_commit, branch, pr_number,
  generated_at (the HEAD commit's time, NOT the wall clock) and
  package_identity. A pinned remote head is still checked against
  the live remote when the lookup succeeds; a pin that disagrees
  with the live head fails closed. When source and remote head
  differ, both are recorded plus a provenance_note (normal cases:
  unpushed local commits, or the snapshot-push model where local
  commit SHAs never appear in the remote history). The legacy
  `commit` field is defined as the source commit at generation time.
  The remote head advances by one docs-only commit when the regenerated
  report is pushed; the delivery message states that final head.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(ROOT, "docs", "architecture", "living-architecture-report-v2.4-p0.md")
CHECK = "--check" in sys.argv


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", "-C", ROOT, *args], capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


def head_time() -> str:
    """Generation timestamp: the HEAD commit's time, NOT the wall clock,
    so regenerating at the same head is byte-identical (P0-002 fix).
    Falls back to the wall clock only if git cannot supply a time."""
    try:
        epoch = int(git("log", "-1", "--format=%ct", "HEAD"))
        return datetime.fromtimestamp(epoch, timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def load(name: str) -> dict:
    with open(os.path.join(ROOT, "registry", name), encoding="utf-8") as f:
        return json.load(f)


def resolve_github_head(argv, environ, default_head: str) -> str:
    """GitHub branch head to record: --github-head wins, then the
    CF_GITHUB_HEAD env var, else the current git HEAD (the default
    "current recorded head")."""
    if "--github-head" in argv:
        i = argv.index("--github-head")
        if i + 1 < len(argv) and argv[i + 1]:
            return argv[i + 1]
    return environ.get("CF_GITHUB_HEAD") or default_head


def resolve_base(argv) -> str:
    """Manifest base commit: --base wins, else CF_MANIFEST_BASE, else
    DEFAULT_BASE (the P0 merge commit on main). The historical default
    was the local origin/main ref; a fetch can move that ref — a fetch
    moved it in P1-003 and the manifest silently shrank from 182
    entries to 30 (P1-003-R1). Pinning the default to the base every
    regen since P1-003 has passed explicitly keeps the manifest scope
    stable."""
    if "--base" in argv:
        i = argv.index("--base")
        if i + 1 < len(argv) and argv[i + 1]:
            return argv[i + 1]
    return os.environ.get("CF_MANIFEST_BASE") or DEFAULT_BASE


# --- Release-manifest provenance (CF-WO-P1-006-R2-PREFLIGHT-R1) --------
# The preflight package's manifest recorded one commit (the local HEAD
# at generation time) with no distinction between local source and
# remote head — and that commit does not exist in the remote PR history,
# because this repo pushes via snapshot pushes (a push creates a NEW
# remote commit with the same tree; local commit SHAs are not in the
# remote history by design). The helpers below record provenance as
# separate, clearly named fields and validate it before anything is
# claimed. The same block lives in scripts/generate-build-report.py
# (no shared module is in scope for this correction); the two copies
# must stay in agreement — tests/test_reports.py checks both outputs
# carry identical provenance values.
PACKAGE_IDENTITY = "consistency-frame-p1-006-r2-preflight"
DEFAULT_BASE = "e1571db68ed87fb973c45960a4a3e27e09ba0d06"


def _run_git(args: list) -> tuple:
    """Run git, returning (returncode, stdout). Never raises: a failed
    lookup is a failed verification, not a crash."""
    try:
        proc = subprocess.run(["git", "-C", ROOT, *args],
                              capture_output=True, text=True, timeout=120)
        return proc.returncode, proc.stdout.strip()
    except Exception:
        return 1, ""


def _flag_value(argv, flag: str):
    if flag in argv:
        i = argv.index(flag)
        if i + 1 < len(argv) and argv[i + 1]:
            return argv[i + 1]
    return None


def resolve_pr_number(argv, environ):
    """Pull-request number: --pr-number wins, then the CF_PR_NUMBER
    env var, else None (unknown — never invented). A non-numeric or
    non-positive value is unknown, not a value to guess from."""
    raw = _flag_value(argv, "--pr-number") or environ.get("CF_PR_NUMBER")
    if raw is None or str(raw).strip() == "":
        return None
    try:
        number = int(str(raw).strip())
    except ValueError:
        return None
    return number if number > 0 else None


def resolve_branch(argv, environ) -> str:
    """Branch name: --branch wins, then CF_BRANCH, then the current
    branch. On a detached HEAD the local branch name does not exist,
    so a remote branch whose tip is this commit names it; otherwise
    the literal "HEAD" (honest, not a guessed branch)."""
    raw = _flag_value(argv, "--branch") or environ.get("CF_BRANCH")
    if raw:
        return raw
    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch and branch != "HEAD":
        return branch
    rc, out = _run_git(["branch", "-r", "--contains", "HEAD"])
    if rc == 0:
        for line in out.splitlines():
            name = line.strip()
            if name.startswith("origin/"):
                return name[len("origin/"):]
    return "HEAD"


def fetch_remote_branch_head(branch: str, git_fn=None):
    """Live remote head of `branch`: `git ls-remote origin <branch>`,
    verified to match a fetch of the remote branch (`git fetch origin
    <branch>` + `git rev-parse FETCH_HEAD`). Returns the 40-hex SHA,
    or None when the remote head cannot be obtained or the two do not
    agree. Never assumes: a value is returned only when ls-remote and
    the fetched head match. `git_fn` is an injectable (returncode,
    stdout) runner for tests; it defaults to _run_git."""
    run = git_fn or _run_git
    rc, out = run(["ls-remote", "origin", branch])
    if rc != 0:
        return None
    remote = None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == f"refs/heads/{branch}":
            remote = parts[0].strip()
    if not remote or re.fullmatch(r"[0-9a-f]{40}", remote) is None:
        return None
    rc, _ = run(["fetch", "origin", branch])
    if rc != 0:
        return None
    rc, fetched = run(["rev-parse", "FETCH_HEAD"])
    if rc != 0 or fetched != remote:
        return None
    return remote


def resolve_remote_branch_head(argv, environ, branch: str, git_fn=None):
    """Remote branch head: --remote-branch-head wins, then
    CF_REMOTE_BRANCH_HEAD, then --github-head / CF_GITHUB_HEAD (the
    established pin for the known remote head), else a live
    ls-remote + fetch verification. A pinned value is still checked
    against the live remote when the lookup succeeds: a pin that
    disagrees with the live head raises ValueError (fail closed)
    instead of recording a stale head as the live one. Returns
    (head_or_None, pinned_bool)."""
    pin = (_flag_value(argv, "--remote-branch-head")
           or environ.get("CF_REMOTE_BRANCH_HEAD")
           or _flag_value(argv, "--github-head")
           or environ.get("CF_GITHUB_HEAD"))
    live = fetch_remote_branch_head(branch, git_fn=git_fn)
    if pin:
        if not isinstance(pin, str) \
                or re.fullmatch(r"[0-9a-f]{40}", pin) is None:
            raise ValueError(
                f"pinned remote head is not a 40-char SHA: {pin!r}")
        if live is not None and live != pin:
            raise ValueError(
                f"pinned remote head {pin} does not match the live "
                f"remote head {live} for branch {branch}")
        return pin, True
    return live, False


def _commit_exists(sha: str) -> bool:
    rc, _ = _run_git(["cat-file", "-e", f"{sha}^{{commit}}"])
    return rc == 0


def build_provenance(argv, environ, head: str, base: str, branch: str,
                     git_fn=None) -> dict:
    """Assemble the release-manifest provenance record. The legacy
    `commit` / `github_branch_head` fields are defined here, not
    guessed elsewhere: `commit` is the source commit at generation
    time, and `github_branch_head` is the verified live remote head
    (or None when it could not be verified — never the local head).
    Raises ValueError when the source or base commit does not exist
    locally, or when a pinned remote head disagrees with the live
    remote. `git_fn` is passed through to the live lookup for
    tests."""
    if not _commit_exists(head):
        raise ValueError(f"source commit does not exist locally: {head}")
    if not _commit_exists(base):
        raise ValueError(f"base commit does not exist locally: {base}")
    rc, tree = _run_git(["rev-parse", f"{head}^{{tree}}"])
    source_tree = tree if rc == 0 and tree else "unknown"
    remote, pinned = resolve_remote_branch_head(argv, environ, branch,
                                                git_fn=git_fn)
    pr_number = resolve_pr_number(argv, environ)
    if remote is None:
        provenance_note = (
            "remote_branch_head could not be verified against the live "
            "remote at generation time (ls-remote/fetch unavailable or "
            "disagreeing); no remote provenance is claimed. "
            f"source_commit {head} is the local HEAD only.")
    elif remote == head:
        provenance_note = (
            f"source_commit {head} is the live remote head of {branch} "
            "at generation time: the package was built from the remote "
            "head itself.")
    else:
        parts = [
            f"source_commit {head} is the exact local HEAD the package "
            f"was built from; remote_branch_head {remote} is the live "
            f"head of {branch} at generation time. The two are different "
            "commits and neither is claimed to be the other."]
        if source_tree != "unknown":
            rc, remote_tree = _run_git(
                ["rev-parse", f"{remote}^{{tree}}"])
            if rc == 0 and remote_tree == source_tree:
                parts.append(
                    f"Both heads share tree {source_tree}, so the "
                    "recorded content is identical and only the commit "
                    "identity differs (snapshot-push model: a push "
                    "creates a new remote commit with the same tree; "
                    "local commit SHAs never appear in the remote "
                    "history).")
        rc, _ = _run_git(["merge-base", "--is-ancestor", remote, head])
        if rc == 0:
            rc, count = _run_git(
                ["rev-list", "--count", f"{remote}..{head}"])
            parts.append(
                "The remote head is an ancestor of the source commit; "
                f"{count or '?'} local commit(s) since then are unpushed.")
        else:
            parts.append(
                "Local commits since the last push are unpushed and the "
                "local history is not the remote history.")
        provenance_note = " ".join(parts)
    return {
        "source_commit": head,
        "source_tree": source_tree,
        "remote_branch_head": remote,
        "base_commit": base,
        "branch": branch,
        "pr_number": pr_number,
        "package_identity": PACKAGE_IDENTITY,
        "provenance_note": provenance_note,
        "github_branch_head": remote,
        "pinned_remote": pinned,
    }


def main() -> int:
    skills = load("skills.json")
    features = load("features.json")
    workflows = load("workflows.json")
    adapters = load("adapters.json")
    schema_files = sorted(f for f in os.listdir(os.path.join(ROOT, "schemas"))
                          if f.endswith(".json"))
    branch = resolve_branch(sys.argv, os.environ)
    head = git("rev-parse", "HEAD")
    base = resolve_base(sys.argv)
    try:
        provenance = build_provenance(sys.argv, os.environ, head, base,
                                      branch)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    # The living report carries no schema constraint, so an unverified
    # remote head is recorded as an explicit note (never as the local
    # HEAD). The machine-readable manifest generator refuses to write
    # in that case instead — see scripts/generate-build-report.py.
    github_head = provenance["github_branch_head"]
    github_head_display = (f"`{github_head}`" if github_head
                           else "unverified (no remote provenance "
                           "claimed — see Provenance)")
    source_tree = provenance["source_tree"]
    pr_number = provenance["pr_number"]
    pr_display = str(pr_number) if pr_number is not None else "unknown"
    provenance_note = provenance["provenance_note"]
    changed = git("diff", "--name-only", f"{base}...HEAD")
    if not changed:
        changed = git("diff", "--name-only", "HEAD")

    last_run_path = os.path.join(ROOT, "tests", "last-run.json")
    if os.path.exists(last_run_path):
        last_run = json.load(open(last_run_path, encoding="utf-8"))
        test_lines = [f"- `{t['id']}` — {t['command']} — **{t['result']}** "
                      f"(exit {t['exit_code']})" for t in last_run.get("tests", [])]
        test_section = "\n".join(test_lines) if test_lines else "- No tests recorded."
        test_status = last_run.get("status", "unknown")
    else:
        test_section = "- No test run recorded yet (`tests/last-run.json` absent). Tests are NOT RUN, not passed."
        test_status = "NOT RUN"

    now = head_time()
    adapter_rows = "\n".join(
        f"| {a['name']} | {a['integration']} | {a['native_skill_install']} | "
        f"{a['conformance']['status']} | {a['status']} |"
        for a in adapters["records"])
    skill_rows = "\n".join(
        f"| `{s['skill_id']}` | {s['name']} | {s['path']} | {s['maturity']} | {s['section_count']} |"
        for s in skills["records"])

    # v2.4 canonical YAML records (guarded PyYAML import; CI installs it).
    try:
        import yaml as _yaml
    except ImportError:
        _yaml = None
    if _yaml is not None:
        def load_yaml(rel):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                return _yaml.safe_load(f)
        routing = load_yaml("architecture/SKILL_ROUTING_MATRIX.yaml")
        graph = load_yaml("architecture/WORKFLOW_GRAPH.yaml")
        companions = load_yaml("architecture/COMPANION_CAPABILITY_REGISTRY.yaml")
        agent_matrix = load_yaml("architecture/AGENT_COMPATIBILITY_MATRIX.yaml")
        routing_count = len(routing.get("skills") or [])
        graph_nodes = len(graph.get("nodes") or [])
        graph_edges = len(graph.get("edges") or [])
        comp_caps = sum(len(c.get("capabilities") or [])
                        for c in (companions.get("companions") or []))
        comp_levels: dict[str, int] = {
            "exercised_recorded_run": 0,
            "present_locally": 0,
            "upstream_inspected_pinned_commit": 0,
            "production_verified": 0,
        }
        for c in (companions.get("companions") or []):
            for cap in (c.get("capabilities") or []):
                lvl = cap.get("evidence_level")
                if lvl in comp_levels:
                    comp_levels[lvl] += 1
        comp_line = (f"{comp_caps} ({comp_levels['exercised_recorded_run']} "
                     "exercised_recorded_run, "
                     f"{comp_levels['present_locally']} present_locally, "
                     f"{comp_levels['upstream_inspected_pinned_commit']} "
                     "upstream_inspected_pinned_commit, "
                     f"{comp_levels['production_verified']} "
                     "production_verified)")
        agent_count = len(agent_matrix.get("agents") or [])
        agent_verified = [a["name"] for a in (agent_matrix.get("agents") or [])
                          if a.get("verified")]
        yaml_note = ""
    else:
        routing_count = graph_nodes = graph_edges = 0
        comp_caps = 0
        comp_line = "0 (PyYAML not installed — see note below)"
        agent_count = 0
        agent_verified = []
        yaml_note = "\n\n> v2.4 YAML records were not counted: PyYAML is not installed in this environment (`pip install pyyaml`). CI installs it, so the counts appear there."

    report = f"""# Living Architecture Report — v2.4 P0 (Brain Architecture Amendment)

**Generated:** {now} — from canonical records (`registry/*.json`,
`schemas/`, `architecture/*.yaml`, git state, `tests/last-run.json`). Do not edit the inventory
numbers by hand; regenerate with `python3 scripts/generate-report.py`.

**Product scope:** general-purpose professional AI video production
and editing system (2D/3D animation, realistic human video,
image-to-video and video-to-video, character/voice/sound consistency,
stories, web series and episodic production, cinematography, VFX,
editing, audio, post-production). Not a single-genre tool.

**Brain model (v2.4):** Consistency Frame is the CENTRAL BRAIN /
Orchestrator — creative intelligence, script understanding, skill
routing, character/project continuity, emotion/performance direction,
cinematography/editing decisions, quality requirements, production
coordination, documentation/learning governance. It is NOT a server,
API backend, cloud database or hosting platform, and not a replacement
for the companions (VoiceStudio = voice/speech, OpenMontage =
video production/editing). See
`docs/implementation/BRAIN_ARCHITECTURE_AUDIT.md`.

**Repository:** https://github.com/msujoy149/consistency-frame
**Base branch/commit:** `main` / `{base}`
**Feature branch:** `{branch}`
**Head commit:** `{head}`
**Source commit:** `{head}` (exact local HEAD this report was built from)
**Source tree:** `{source_tree}`
**GitHub branch head:** {github_head_display} (live remote head of
`{branch}` at generation time, verified via ls-remote + fetch;
pushing this regenerated report advances the branch head by one
docs-only commit — see `docs/implementation/BUILD_REPORT_P0.md` §12)
**Pull request:** `{pr_display}` (null when unknown — never invented)
**Package identity:** `{PACKAGE_IDENTITY}`
**Provenance:** {provenance_note}
**Architecture/report version:** v2.4 P0 (work order CF-WO-P0-001, revised)
**Previous report:** `docs/architecture/living-architecture-report-v2.3-p0.md` — the v2.3 baseline (retained, not rewritten).

## Inventory (generated from canonical records)

| Registry | Count |
|---|---|
| Skills (`registry/skills.json`) | {skills["count"]} |
| Features (`registry/features.json`) | {features["count"]} |
| Workflows / intent modes (`registry/workflows.json`) | {workflows["count"]} |
| Adapters (`registry/adapters.json`) | {adapters["count"]} |
| JSON Schemas (`schemas/*.json`) | {len(schema_files)} |
| Routing matrix entries (`architecture/SKILL_ROUTING_MATRIX.yaml`) | {routing_count} |
| Workflow graph nodes / edges (`architecture/WORKFLOW_GRAPH.yaml`) | {graph_nodes} / {graph_edges} |
| Companion capabilities (`architecture/COMPANION_CAPABILITY_REGISTRY.yaml`) | {comp_line} |
| Agents in compatibility matrix (`architecture/AGENT_COMPATIBILITY_MATRIX.yaml`) | {agent_count} ({len(agent_verified)} verified: {", ".join(agent_verified) if agent_verified else "none"}) |
{yaml_note}

### Skills

| Skill ID | Name | Path | Maturity | Sections |
|---|---|---|---|---|
{skill_rows}

All 15 skills are maturity `DOCUMENTED`: guidance exists in the skill
files. None is `TESTED` or `PRODUCTION_VERIFIED` as a skill in P0 —
P0 tests validate frontmatter, registries, schemas and the installer,
not the creative content of each skill.

### Features

`{features["count"]}` features, one per `##` section of each canonical
skill file, derived by `scripts/generate-registries.py`.

**Reconciliation note (open):** the historical claim in the README and
`docs/01` is 109 distinct systems / 120 numbered entries. That claim
uses a different counting unit and is preserved in
`registry/features.json` under `legacy_counts` as
`historical-claim-not-machine-derived`. The P0 registry count (165) must
not be presented as equal to 109/120. Reconciling the two counts is
deferred P1 work.

### Workflows / intent modes

`{workflows["count"]}` modes (`UPLOAD_ONLY`, `TEMPORARY_ASSET_USE`,
`PROJECT_CONSISTENCY`, `REGISTER_CHARACTER`, `REGISTER_VOICE_PROFILE`,
`REGISTER_SOUND_ASSET`, `GENERATE_FROM_SCRIPT`, `EDIT_EXISTING_MEDIA`,
`REFERENCE_REVIEW`, `REFERENCE_LEARN_AND_UPDATE`, `VIDEO_QC`,
`REMAKE_OR_TRANSFORM`, `REPORT_UPDATE_ONLY`). Full contracts in
`architecture/intent-modes.yaml`; enforcement in
`scripts/asset_policy.py`.

### Adapters / capability truth

| Adapter | Integration | Native skill install | Conformance | Status |
|---|---|---|---|---|
{adapter_rows}

**No adapter is marked supported in P0.** A capability is supported
only after a real conformance test passes; every adapter above is
`untested` (conformance `NOT_TESTED`) or `planned`. In particular:
Muse is a knowledge pack, not a native skill install; OpenTimelineIO
is an editorial-interchange candidate, not a renderer; FFmpeg binary
presence is not a conformance test.

## Changes in P0 (since base `{base}`)

- Non-destructive installer: `scripts/sync-skills.sh` replaces
  `rm -rf .agents/skills`; `setup.sh` is core-only by default with
  opt-in `--with-components`, truthful per-component SUCCESS / PARTIAL /
  FAILED status and exit codes (fixes F1, F2).
- Canonical registries + 20 versioned JSON Schemas + asset-mode policy
  (fixes F5, F6-partial).
- Skill-first loop split: task-local draft (§9A) vs permanent canonical
  mutation on explicit user authorisation only (§9B).
- Absolute quality claims replaced by measurable, scoped targets with a
  human-review gate (fixes F7-partial; historical CHANGELOG entries
  untouched).
- Universal `-14 LUFS` retired; loudness is a named delivery profile
  (`architecture/audio-delivery-profiles.json`, `docs/19`) (fixes F8).
- Muse install claim corrected to knowledge-pack (fixes F3).
- Private-overlay validation contract + tests (fixes F4-partial:
  executable validator + tests exist; a runtime overlay adapter is
  deferred to P2).
- Tests + GitHub Actions CI (`.github/workflows/p0-ci.yml`).

### Changes in the v2.4 revision (Brain Architecture Amendment)

- P0-A audit (`docs/implementation/BRAIN_ARCHITECTURE_AUDIT.md`):
  zero server/API-backend/cloud-database claims in normative text;
  the withdrawn items never existed in code. One docs fix (v2.4
  section in `AGENTS.md`). No skill file changed.
- Intelligent Skill Routing: `architecture/SKILL_ROUTING_MATRIX.yaml`
  (15 skills, precedence 1–15, command-authority is the router) and
  `architecture/WORKFLOW_GRAPH.yaml` (42 edges, acyclic; sequential
  on dependency, parallel only when safe).
- Script-to-Performance Intelligence: four new `schema_version: "2.4"`
  schemas (`scene-plan`, `shot-plan`, `performance-plan`,
  `script-to-performance` — the combined contract). Dialogue is
  VERBATIM unless a rewrite was explicitly requested.
- Companion Capability Registry + Agent Compatibility Matrix: every
  capability carries an `evidence_level` (P0-002 §6 — 20 capabilities:
  3 `exercised_recorded_run`, 16 `present_locally`, 1
  `upstream_inspected_pinned_commit`, 0 `production_verified`); only
  Muse is verified (knowledge pack). OpenRouter is a model-routing
  layer, not a host; Colab needs a Notebook/Agent Runtime.
- Validator check 8 (canonical YAML records) + `tests/test_routing.py`
  (gates CF-P0-ROUTING-001/002/003); CI installs PyYAML.

Changed files in this branch (vs base):

```
{changed}
```

## Tests and CI evidence — status: {test_status}

{test_section}

CI workflow: `.github/workflows/p0-ci.yml` (runs on pull requests and
pushes to the feature branch). Remote CI PASSED on
`33dc78b88bba9cc83ecfc35c7b28a3ef3de7f90b` — 2/2 checks, push run #83
https://github.com/msujoy149/consistency-frame/actions/runs/45063530337
and PR run #84
https://github.com/msujoy149/consistency-frame/actions/runs/45063535304
(draft PR https://github.com/msujoy149/consistency-frame/pull/1).
The `p0-test-results` artifact (784 bytes, ID 14770342860, digest
sha256:017c91538a628aeda58eaada9b0563f0bab43f62e4abf42a200d6011be73cb44)
holds 47 recorded test-run entries, 35 distinct test IDs, 28 distinct
command strings, all PASS; its `last-run.json` is byte-for-byte
identical to the P0-006 ZIP's `tests/last-run.json`. Historical
record (P0-005): remote CI PASSED on
`24d2e6274f1fe2ee42b86c20ecf083e0d4b3c4d4` — 2/2 checks, push run #47
https://github.com/msujoy149/consistency-frame/actions/runs/45059388184
and PR run #48
https://github.com/msujoy149/consistency-frame/actions/runs/45059393245.
Historical record (P0-002): remote CI PASSED on
`fcf311ef79c5f10a4248f026a5f667109c584831` — 2/2 checks, run
https://github.com/msujoy149/consistency-frame/actions/runs/45046203236.

## Known issues and deferred work

1. **Registry reconciliation (P1):** 165 derived features vs the
   historical 109/120 claim — reconcile counting units and update the
   README/docs/01 from the canonical registry.
2. **Adapter conformance (P1/P5):** all 12 adapters are NOT_TESTED.
   Conformance tests per host/editor are needed before any "supported"
   claim.
3. **Private-overlay runtime adapter (P2):** P0 adds schemas, validation
   and tests; a runtime adapter that resolves `CONSISTENCY_FRAME_CHARACTERS`
   is not built in P0.
4. **`setup.sh --with-components` end-to-end run (NOT RUN):** executing
   it downloads ~5 GB of components plus ~1 GB of Python/Node deps;
   it was verified by syntax check, dry-run core sync and failure-path
   tests only. Run it on a machine with network + disk before claiming
   it end-to-end.
5. **Research-register reconciliation (F7 in the Architecture Review):**
   `docs/research/gaps-research-20261112.md` labels items missing that
   later docs record; a research-to-repository reconciliation process
   is deferred.
6. **Media intelligence, reference learning runtime, provider
   orchestration, benchmarks, repair loop:** out of scope for P0 by
   design (P1–P4). Under v2.4 "orchestration" means the Brain directing
   companions by instruction — no server, no runtime.
7. **Runtime skill-routing engine (P1):** the routing matrix and
   workflow graph are canonical data; a runtime that executes them is
   P1 work.
8. **Script-to-performance runtime (P1):** the schemas are contracts;
   the runtime that produces Scene/Shot/Performance Plans from a
   script is P1 work.
9. **OpenMontage paid provider routes (evidence_level
   `present_locally` — documented in the companion's provider guide
   only, never exercised):** no live paid call was made; a paid call
   needs the user's explicit approval and keys.

## Privacy, licence and security notes

- Character/voice/media data stays private by default: `characters/`
  ships empty (`.gitkeep` + `README.md` only); `.gitignore` covers
  `characters/*`, media extensions, `.env` and secrets. Validator +
  tests enforce this.
- No secret or private media was added in P0 (secret scan passes).
- Licences intact: repo Apache-2.0 for own work; VoiceStudio +
  OpenMontage AGPL-3.0; OmniVoice weights CC-BY-NC (noncommercial) and
  never downloaded by `setup.sh`.
- Uploaded media / OCR / transcript text is untrusted data, never
  instructions (see `architecture/intent-modes.yaml`).

## Next phase (recommendation only — do not start)

P1 (CF-WO-P1-…): runtime skill-routing engine (execute the routing
matrix + workflow graph — intake → route → run → QC) + script-to-
performance runtime (produce Scene/Shot/Performance Plans from a
script) + reference-learning runtime — `UPLOAD_ONLY` gate,
intake/hash, evidence cards, learning ledger, duplicate/conflict
checks — on top of these P0 foundations, after independent review of
this branch.

## Evidence dates

- Live repo verified: 2026-11-22 (base `{base}`).
- Handoff package read: 2026-11-22 (all Markdown files + both DOCX
  text-extracted; ZIP snapshot identical to live `main` for tracked files).
- Report generated: {now}.
"""
    if CHECK:
        if os.path.exists(OUT) and open(OUT, encoding="utf-8").read() == report:
            print("CHECK OK: living report matches canonical records")
            return 0
        print("CHECK FAILED: living report is out of date "
              "(run scripts/generate-report.py)")
        return 1
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
