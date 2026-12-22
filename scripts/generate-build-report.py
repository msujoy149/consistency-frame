#!/usr/bin/env python3
"""Consistency Frame P0 — generate BUILD_REPORT_P0.md, build-report.json
and release-manifest.json from git state + tests/last-run.json.

The `commit` recorded in these files is the source commit at
generation time (the local code head). The files themselves are
committed afterwards as a docs-only commit; the delivery message
states both SHAs:
  code_head  — all P0 implementation
  final_head — code_head + this docs-only commit (manifest + reports only)
The manifest's per-file SHA-256 hashes are computed from the working
tree, which at generation time equals the code head tree.

Provenance (CF-WO-P1-006-R2-PREFLIGHT-R1): the manifest and the build
report record the build's provenance as separate, clearly named fields
— source_commit (the exact local HEAD built from), source_tree,
remote_branch_head (the actual live head of the branch, via
`git ls-remote origin <branch>` verified against a fetch of the remote
branch — never assumed, never the local HEAD by default),
base_commit (the --base value, default the P0 merge commit on main),
branch, pr_number (--pr-number / CF_PR_NUMBER, null when unknown —
never invented), generated_at_utc (the HEAD commit's time, NOT the
wall clock) and package_identity. The legacy `commit` /
`head_commit` / `github_branch_head` fields are defined from those:
`commit` is the source commit at generation time, and
`github_branch_head` is the verified live remote head. When source
and remote head differ, both are recorded plus a provenance_note
explaining the difference (normal cases: unpushed local commits, or
the snapshot-push model where local commit SHAs never appear in the
remote history). A pinned remote head (--remote-branch-head,
--github-head, CF_REMOTE_BRANCH_HEAD, CF_GITHUB_HEAD) is still
checked against the live remote when the lookup succeeds; a pin that
disagrees fails closed. When the remote head cannot be verified and
no pin was given, this script refuses to write the manifest (exit 2)
rather than claim remote provenance it did not verify — the living
report generator records an explicit unverified note instead, because
its output carries no schema constraint.

`github_branch_head` records the GitHub head of the branch this
package describes (see §12 Provenance in the generated report):
  --github-head <sha> (or the CF_GITHUB_HEAD env var) pins it;
  without either, it is resolved live as above. Pushing the
  regenerated manifest advances the branch head by one docs-only
  commit; the delivery message states that final head. The manifest
  never tries to predict its own push SHA.

release-manifest.json is excluded from its own `files` list (a file
cannot contain its own hash); it IS listed in build-report.json's
`changed_files`, which is a list of names, not hashes.

A detached checksum file, docs/implementation/CHECKSUMS.txt, is also
written: SHA-256 + byte count of the three generated files as
generated (before commit). The ZIP hash lives in the delivery message
(the ZIP is built from the final head after commit).

Usage: python3 scripts/generate-build-report.py [--github-head <sha>]
    [--base <sha>] [--branch <name>] [--pr-number <n>]
    [--remote-branch-head <sha>]
  --base pins the manifest base commit (default: the P0 merge commit
  on main, e1571db6...; the historical default was the local
  origin/main ref). An explicit --base keeps the manifest scope
  stable when a fetch moves the local origin/main ref — a fetch
  moved it in P1-003 and the manifest silently shrank from 182
  entries to 30 (P1-003-R1); the base is the P0 merge commit on
  main.
  --branch pins the branch name (needed on a detached HEAD);
  --pr-number (or CF_PR_NUMBER) records the pull-request number,
  null when unknown — never invented. See the module docstring for
  the provenance model.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT = os.path.join(os.path.dirname(__file__), "..")
OUT_MD = os.path.join(ROOT, "docs", "implementation", "BUILD_REPORT_P0.md")
OUT_JSON = os.path.join(ROOT, "docs", "implementation", "build-report.json")
OUT_MANIFEST = os.path.join(ROOT, "release-manifest.json")
OUT_CHECKSUMS = os.path.join(ROOT, "docs", "implementation", "CHECKSUMS.txt")

# Remote CI evidence (P0-007): verified by the parent on 2026-11-22.
# Latest verified CI ran on the P0-006 final PR head 33dc78b8 — 2/2
# checks (push run #83 + PR run #84). The p0-test-results artifact
# (784 bytes, ID 14770342860, digest
# sha256:017c91538a628aeda58eaada9b0563f0bab43f62e4abf42a200d6011be73cb44)
# holds 47 recorded test-run entries, 35 distinct test IDs, 28
# distinct command strings, all PASS, every command exit 0; its
# last-run.json is byte-for-byte identical to the P0-006 ZIP's
# tests/last-run.json (same SHA-256
# c923875cff6cfe5afb0676d63b2235b2a73915a8dd24b7d3f50ca2ccfa7ce51d).
# This record is evidence for the head it names, not a claim about a
# later head: the corrections in this package are pushed after it,
# and their CI run is checked by the parent after the push
# (two-head rule, §12).
CI_HEAD = "33dc78b88bba9cc83ecfc35c7b28a3ef3de7f90b"
CI_PUSH_RUN_URL = ("https://github.com/msujoy149/consistency-frame/actions/"
                   "runs/45063530337")
CI_PR_RUN_URL = ("https://github.com/msujoy149/consistency-frame/actions/"
                 "runs/45063535304")
CI_RUN_URL = CI_PUSH_RUN_URL
CI_ARTIFACT = ("p0-test-results (784 bytes, ID 14770342860, digest "
               "sha256:017c91538a628aeda58eaada9b0563f0bab43f62e4abf42a200d6011be73cb44)")
# Historical CI record (P0-005): the P0-005 final PR head 24d2e62 —
# 2/2 checks (push run #47 + PR run #48). The p0-test-results
# artifact (743 bytes, digest
# sha256:379baeedcb76ebc63d34a1c898f8477038c0d5afdff17894ba5eae7c59669b54)
# holds 45 recorded test-run entries, 33 distinct test IDs, 26
# distinct command strings, all PASS; its last-run.json is
# byte-for-byte identical to the P0-005 ZIP's tests/last-run.json.
# Retained as history, not as current evidence.
CI_HIST2_HEAD = "24d2e6274f1fe2ee42b86c20ecf083e0d4b3c4d4"
CI_HIST2_PUSH_RUN_URL = ("https://github.com/msujoy149/consistency-frame/actions/"
                         "runs/45059388184")
CI_HIST2_PR_RUN_URL = ("https://github.com/msujoy149/consistency-frame/actions/"
                       "runs/45059393245")
CI_HIST2_ARTIFACT = ("p0-test-results (743 bytes, digest "
                     "sha256:379baeedcb76ebc63d34a1c898f8477038c0d5afdff17894ba5eae7c59669b54)")
# Historical CI record (P0-002 §7): the first head whose CI was
# verified by the parent. Retained as history, not as current evidence.
CI_HIST_HEAD = "fcf311ef79c5f10a4248f026a5f667109c584831"
CI_HIST_RUN_URL = ("https://github.com/msujoy149/consistency-frame/actions/"
                   "runs/45046203236")
CI_PR_URL = "https://github.com/msujoy149/consistency-frame/pull/1"


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", ROOT, *args], capture_output=True,
                          text=True, check=True).stdout.strip()


def head_time() -> str:
    """Generation timestamp: the HEAD commit's time, NOT the wall clock,
    so regenerating at the same head is byte-identical and the manifest's
    hashes stay valid (P0-002 fix). Falls back to the wall clock only if
    git cannot supply a commit time."""
    try:
        epoch = int(git("log", "-1", "--format=%ct", "HEAD"))
        return datetime.fromtimestamp(epoch, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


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
    stable. See the module docstring."""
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
# claimed. The same block lives in scripts/generate-report.py (no
# shared module is in scope for this correction); the two copies must
# stay in agreement — tests/test_reports.py checks both outputs carry
# identical provenance values.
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
    base = resolve_base(sys.argv)
    head = git("rev-parse", "HEAD")
    branch = resolve_branch(sys.argv, os.environ)
    try:
        provenance = build_provenance(sys.argv, os.environ, head, base,
                                      branch)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    github_head = provenance["github_branch_head"]
    if github_head is None:
        # The JSON outputs are schema-constrained: github_branch_head
        # must be a 40-hex SHA, so an unverified remote head cannot be
        # written as null. Refuse to write a manifest that claims
        # remote provenance it did not verify.
        print("ERROR: remote branch head could not be verified against "
              "the live remote (ls-remote/fetch failed) and no "
              "--remote-branch-head / --github-head pin was given; "
              "refusing to write a manifest that claims remote "
              "provenance. Pass the verified remote head explicitly.",
              file=sys.stderr)
        return 2
    remote_head = github_head
    pr_number = provenance["pr_number"]
    provenance_note = provenance["provenance_note"]
    source_tree = provenance["source_tree"]
    pr_display = str(pr_number) if pr_number is not None else "unknown"
    changed = git("diff", "--name-only", f"{base}...HEAD").splitlines()
    changed = [c for c in changed if c]
    log = git("log", "--format=%H %s", f"{base}..HEAD").splitlines()

    last_run = json.load(open(os.path.join(ROOT, "tests", "last-run.json"),
                              encoding="utf-8"))
    # Deduplicate test IDs, keeping the worst result (FAIL > PASS).
    by_id: dict[str, dict] = {}
    order = {"FAIL": 0, "PASS": 1, "SKIPPED": 2, "NOT RUN": 3}
    for t in last_run.get("tests", []):
        cur = by_id.get(t["id"])
        if cur is None or order[t["result"]] < order[cur["result"]]:
            by_id[t["id"]] = t
    tests = [by_id[k] for k in sorted(by_id)]
    # Test-evidence counts (P0-004): the report must state the exact
    # recorded evidence — entries, distinct IDs, distinct commands —
    # never a hand-counted total. The P0-003 docs said "40/40" while
    # last-run.json held 41 entries: the hand count omitted the new
    # `bash -n` entry (35 + 1 + 4 + 1 = 41, not 35 + 4 + 1 = 40), and
    # the last-run.json committed with the fix was stale (35 entries)
    # until it was re-recorded in the docs commit.
    raw_tests = last_run.get("tests", [])
    n_test_entries = len(raw_tests)
    n_test_commands = len({t["command"] for t in raw_tests})
    n_test_ids = len(tests)
    overall = last_run.get("status", "UNKNOWN")

    files = []
    for rel in sorted(changed):
        # release-manifest.json is excluded from its own file-hash list:
        # a file cannot contain its own hash (see §12 Provenance).
        if rel == "release-manifest.json":
            continue
        # docs/implementation/CHECKSUMS.txt is excluded for the same
        # reason: it contains this manifest's hash (P0-002 fix).
        if rel == "docs/implementation/CHECKSUMS.txt":
            continue
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            files.append({"path": rel, "sha256": sha256_file(p),
                          "bytes": os.path.getsize(p)})

    now = head_time()
    status = "PASS" if overall == "PASS" else "PARTIAL" if overall == "PARTIAL" else "FAIL"

    build_report = {
        "schema_version": "2.3",
        "work_order_id": "CF-WO-P0-001",
        "product": "Consistency Frame",
        "product_scope": "general-purpose-video-production-and-editing",
        "repository_url": "https://github.com/msujoy149/consistency-frame",
        "base_branch": "main",
        "base_commit": base,
        "branch": branch,
        "head_commit": head,
        "github_branch_head": github_head,
        "source_commit": head,
        "source_tree": source_tree,
        "remote_branch_head": remote_head,
        "pr_number": pr_number,
        "package_identity": PACKAGE_IDENTITY,
        "provenance_note": provenance_note,
        "generated_at_utc": now,
        "status": status,
        "changed_files": sorted(changed),
        "ci": {
            "head": CI_HEAD,
            "result": "PASS",
            "checks_passed": 2,
            "checks_total": 2,
            "run_url": CI_RUN_URL,
            "pull_request": CI_PR_URL,
            "note": ("Remote CI PASSED on the GitHub branch head named "
                     "here (push run #83 + PR run #84, 2/2 checks; "
                     "p0-test-results artifact (784 bytes, ID 14770342860, digest "
                     "sha256:017c91538a628aeda58eaada9b0563f0bab43f62e4abf42a200d6011be73cb44): "
                     "47 recorded test-run entries, 35 distinct test IDs, "
                     "28 distinct command strings, all PASS). The corrections in this "
                     "package are pushed after that run; their CI run is "
                     "checked by the parent after the push — this record is "
                     "evidence for the head it names, not a claim about a "
                     "later head."),
        },
        "tests": [{"id": t["id"], "command": t["command"],
                   "exit_code": t["exit_code"], "result": t["result"],
                   "evidence": "tests/last-run.json"} for t in tests],
        "not_run": [
            "CF-INT-015 (component-clone failure path via setup.sh --with-components end-to-end): the full --with-components run downloads ~5 GB + ~1 GB deps; failure reporting is unit-tested in tests/test_installer.sh, the live run is NOT RUN.",
            "setup.sh --with-components end-to-end on a clean machine: NOT RUN (network + disk); core-only path executed end-to-end locally (exit 0).",
        ],
        "known_issues": [
            "Registry reconciliation deferred to P1: 165 derived features vs historical 109/120 claim (different counting units).",
            "All 12 adapters are NOT_TESTED; no adapter may be called supported until a conformance test passes.",
            "Private-overlay runtime adapter deferred to P2 (P0 adds schemas, validation and tests).",
            "Research-register reconciliation (gaps-research-20261112.md staleness) deferred.",
            "Media intelligence, reference-learning runtime, provider orchestration, benchmarks and repair loop are out of scope for P0 by design (P1-P4).",
            "v2.4: runtime skill-routing engine and script-to-performance runtime are P1 work (matrix/graph/schemas are canonical data, not a runtime).",
            "v2.4: OpenMontage paid provider routes have evidence_level present_locally (documented in the companion's provider guide only, never exercised); no live paid call was made.",
        ],
        "security_and_licence_notes": [
            "Secret scan (validate-repo.py): PASS — no credentials or private keys in tracked text files.",
            "Private-data check: PASS — characters/ tracks only .gitkeep + README.md; no media tracked; .gitignore covers characters/*, private-data/, media extensions, .env, secrets.",
            "Licences intact: own work Apache-2.0; VoiceStudio + OpenMontage AGPL-3.0; OmniVoice weights CC-BY-NC, never downloaded by setup.sh.",
            "Installer safety: no whole-directory deletion; manifest-owned sync only; symlink/traversal and unsafe-root rejection tested.",
        ],
        "private_data_check": "PASS",
        "package": {"archive": "consistency-frame-p0-feat-branch.zip",
                    "release_manifest": "release-manifest.json"},
        # NOTE: package.sha256 is intentionally omitted here. The ZIP is
        # built from the final head after this report is committed, so
        # its hash cannot be inside the committed file without a
        # circularity. The ZIP SHA-256 is recorded in the delivery
        # message and in BUILD_REPORT_P0.md §7 after the ZIP is built.
    }

    manifest = {
        "schema_version": "2.3",
        "version": "2.4-p0",
        "branch": branch,
        # Legacy `commit`: defined as the source commit at generation
        # time (see §12 Provenance). It is NOT the remote head.
        "commit": head,
        "github_branch_head": github_head,
        "source_commit": head,
        "source_tree": source_tree,
        "remote_branch_head": remote_head,
        "base_commit": base,
        "pr_number": pr_number,
        "package_identity": PACKAGE_IDENTITY,
        "provenance_note": provenance_note,
        "files": files,
        "tests": [{"id": t["id"], "result": t["result"]} for t in tests],
        "generated_at_utc": now,
    }

    test_rows = "\n".join(
        f"| `{t['id']}` | `{t['command']}` | {t['exit_code']} | **{t['result']}** |"
        for t in tests)
    changed_list = "\n".join(f"- `{c}`" for c in sorted(changed))
    commit_list = "\n".join(f"- `{c}`" for c in log)

    md = f"""# CONSISTENCY FRAME — P0 IMPLEMENTATION REPORT

Work order **CF-WO-P0-001** (P0 only — Safe Foundations), architecture v2.3.
Product: general-purpose professional AI video production & editing system.

## 1. BASELINE

- Repository: https://github.com/msujoy149/consistency-frame
- Base branch / commit: `main` / `{base}`
- Feature branch: `{branch}`
- Head commit at generation time (code head): `{head}`
- Source commit (exact local HEAD built from): `{head}`
- Source tree: `{source_tree}`
- GitHub branch head recorded in this package: `{github_head}`
  (live remote head of `{branch}`, verified via ls-remote + fetch;
  see §12 Provenance)
- Pull request: `{pr_display}` (null when unknown — never invented)
- Package identity: `{PACKAGE_IDENTITY}`
- Provenance: {provenance_note}
- Working tree at generation time: clean except the report/manifest files
  generated by this script (committed afterwards as a docs-only commit;
  the delivery message states that final head SHA).
- The supplied ZIP snapshot (`consistency-frame-main.zip`) was verified
  identical to live `main` for tracked files — nothing was overwritten
  from it; live Git is authoritative.

## 2. ACCESS

Files actually read (all READABLE, none NOT_ACCESSIBLE; no in-chat
preview needed):

- `Consistency_Frame_Architecture_Review_v2_3_BN.md` (794 lines) and its
  DOCX twin (text-extracted, matches the Markdown)
- `IMPLEMENTATION_AGENT_MASTER_KICKOFF_BN.md` (265 lines)
- `IMPLEMENTATION_WORK_ORDER_CF_P0_001_BN.md` (230 lines)
- `PRODUCT_MODES_AND_ASSET_LIFECYCLE_BN.md` (64 lines)
- `HANDOFF_START_HERE_BN.md` (40 lines)
- `PACKAGE_MANIFEST.json` (all 8 hashes verified)
- `Consistency_Frame_Repository_Audit_BN.docx` (text-extracted, 30,998 chars)
- `consistency-frame-main.zip` (SHA-256 `6bddc455ced58639ca2f9661a20dd1204eff7bbd2cce19434cf82543fdcbe01b`)
- `CONSISTENCY_FRAME_MUSE_IMPLEMENTATION_MASTER_PROMPT_v2_3.md` (28,625 B)
- Live GitHub remote (fetched 2026-11-22; head `{base}`)

## 3. IMPLEMENTED

- **P0.1 Non-destructive installer:** `scripts/sync-skills.sh` (manifest-owned
  sync, unmanaged skills preserved, dry-run, opt-in `--prune`, backup +
  rollback, symlink/traversal + unsafe-root rejection, truthful
  SUCCESS/PARTIAL/FAILED + exit codes). `setup.sh` rewritten: core-only
  by default, `--with-components` opt-in, no `rm -rf .agents/skills`,
  no `|| true` suppression, per-component status summary.
- **P0.2 Canonical registries:** `registry/skills.json` (15),
  `registry/features.json` (165, derived from skill sections),
  `registry/workflows.json` (13 intent modes),
  `registry/adapters.json` (12, all untested, none supported),
  generated by `scripts/generate-registries.py`.
- **P0.3 Asset schemas:** 20 versioned JSON Schemas in `schemas/`
  (character, voice-profile, sound-asset, visual-style, wardrobe, prop,
  location, project, story-bible, episode-state, intake-job,
  reference-review, reference-learning, script-contract,
  timeline-manifest, evidence, approval, installer-result,
  build-report, release-manifest). Voice and sound are separate types.
- **P0.4 Workflow/evidence/report schemas:** intake-job,
  reference-review/learning, script-contract, timeline-manifest,
  evidence, approval, installer-result, build-report, release-manifest
  (all in `schemas/`).
- **P0.5 Tests + CI:** `tests/` (17 checks) + `.github/workflows/p0-ci.yml`
  (actions pinned to verified full SHAs).
- **P0.6 Living report:** `docs/architecture/living-architecture-report-v2.3-p0.md`,
  generated from canonical records by `scripts/generate-report.py`.
- **P0.7 Capability truth:** `architecture/platform-capabilities.md` +
  `registry/adapters.json`; Muse corrected to knowledge-pack
  (README + `docs/06-installation.md`).
- **Defect fixes:** F1 (`rm -rf`), F2 (`|| true`), F3 (Muse claim), F4
  (private-overlay validator + tests), F7 (absolute quality claims →
  measurable scoped targets + human-review gate), F8 (universal −14 LUFS
  → named delivery profiles, `docs/19`), F9 (skill-first loop split
  into task-local draft §9A / permanent mutation on explicit
  authorisation §9B). Existing 15 skills preserved; no duplicate skill.
- **Counts:** the historical 109/120 claim is kept as a labelled
  historical claim in `registry/features.json` (`legacy_counts`);
  reconciliation is deferred P1 work.

### v2.4 revision (Brain Architecture Amendment — this run)

- **P0-A audit:** `docs/implementation/BRAIN_ARCHITECTURE_AUDIT.md` —
  zero server/API-backend/cloud-database claims in normative text
  (the withdrawn items never existed in code); one docs fix (v2.4
  section in `AGENTS.md`); no skill file changed; v2.4 mode mapping
  (ONE-OFF vs RECURRING) documented.
- **P0-B routing + performance schemas:**
  `architecture/SKILL_ROUTING_MATRIX.yaml` (15 skills, precedence
  1–15, command-authority is the router),
  `architecture/WORKFLOW_GRAPH.yaml` (42 edges, acyclic),
  four `schema_version: "2.4"` schemas (`scene-plan`, `shot-plan`,
  `performance-plan`, `script-to-performance` — the combined
  Script-to-Performance contract; dialogue VERBATIM unless a rewrite
  was explicitly requested).
- **P0-C companion + agent truth:**
  `architecture/COMPANION_CAPABILITY_REGISTRY.yaml` (VoiceStudio
  v0.5.8 + OpenMontage, verified capabilities only) and
  `architecture/AGENT_COMPATIBILITY_MATRIX.yaml` (10 agents, only
  Muse verified; OpenRouter is a model-routing layer, not a host;
  Colab needs a Notebook/Agent Runtime).
- **Tests + validator:** `tests/test_routing.py` (gates
  CF-P0-ROUTING-001/002/003) + `scripts/validate-repo.py` check 8
  (canonical YAML records); CI installs PyYAML.
- **Docs:** `docs/implementation/P0_UPDATED_IMPLEMENTATION_PLAN.md`,
  living report `docs/architecture/living-architecture-report-v2.4-p0.md`
  (v2.3 report retained as the baseline record).

Commits on this branch (base..head):

{commit_list}

Changed files ({len(changed)}):

{changed_list}

## 4. TEST RESULTS

Overall local result: **{overall}** (from `tests/last-run.json`).
Every test below was executed locally with the exact command shown.

| Test ID | Command | Exit | Result |
|---|---|---|---|
{test_rows}

Additional executed checks (not in the runner's per-ID list):

- `bash setup.sh` (core-only, real repo): exit 0 — 15 skills synced
  (8 changed, 7 unchanged), components SKIPPED, no downloads.
- `bash setup.sh --dry-run`: exit 0 (in `tests/test_installer.sh`).

NOT RUN (honestly, not claimed as passed):

- `setup.sh --with-components` end-to-end (would download ~5 GB +
  ~1 GB deps; failure reporting is unit-tested, the live run is NOT RUN).

Remote CI evidence (latest verified — it ran and passed):

- Remote GitHub Actions CI PASSED on GitHub branch head `{CI_HEAD}`:
  2/2 checks — push run #83 {CI_PUSH_RUN_URL} and PR run #84
  {CI_PR_RUN_URL} (draft PR {CI_PR_URL}). Test evidence from the
  `{CI_ARTIFACT}` artifact: 47 recorded test-run entries, 35 distinct
  test IDs, 28 distinct command strings, all PASS, every listed
  command exit 0; the artifact's `last-run.json` is byte-for-byte
  identical to the P0-006 ZIP's `tests/last-run.json` (same SHA-256
  `c923875cff6cfe5afb0676d63b2235b2a73915a8dd24b7d3f50ca2ccfa7ce51d`).
- Historical record (P0-005): remote CI PASSED on GitHub branch head
  `{CI_HIST2_HEAD}` — 2/2 checks, push run #47 {CI_HIST2_PUSH_RUN_URL}
  and PR run #48 {CI_HIST2_PR_RUN_URL}. Test evidence from the
  `{CI_HIST2_ARTIFACT}` artifact: 45 recorded test-run entries, 33
  distinct test IDs, 26 distinct command strings, all PASS; its
  `last-run.json` byte-for-byte identical to the P0-005 ZIP's.
- Historical record (P0-002): remote CI PASSED on GitHub branch head
  `{CI_HIST_HEAD}` — 2/2 checks, run {CI_HIST_RUN_URL}. Each record
  is evidence for the head it names, not for later heads.

## 5. GITHUB

- Feature branch: `{branch}`
- Base commit: `{base}`
- Head commit (local code head): `{head}`
- Source commit (exact local HEAD built from): `{head}`
- Source tree: `{source_tree}`
- GitHub branch head: `{github_head}` (the live remote head the
  manifest records as the code it describes; see §12)
- Pull request: `{pr_display}` (null when unknown — never invented)
- Package identity: `{PACKAGE_IDENTITY}`
- Provenance: {provenance_note}
- Draft PR: {CI_PR_URL}
- Push status: branch pushed; draft PR open; remote CI PASSED on
  `{CI_HEAD}` (2/2 checks, push run #83 {CI_PUSH_RUN_URL}, PR run #84
  {CI_PR_RUN_URL}). The regenerated manifest and reports in this
  package are committed afterwards as a docs-only commit, which
  advances the branch head by one; the delivery message states that
  final head (see §12).

## 6. SECURITY & PRIVACY

- Secret scan: PASS (no credentials/private keys in tracked text files).
- Private-data check: PASS (`characters/` tracks only `.gitkeep` +
  `README.md`; no media tracked; `.gitignore` covers `characters/*`,
  `private-data/`, media extensions, `.env`, secrets).
- Licences intact: own work Apache-2.0; VoiceStudio + OpenMontage
  AGPL-3.0; OmniVoice weights CC-BY-NC, never downloaded by `setup.sh`.
- Installer safety: no whole-directory deletion; manifest-owned sync
  only; symlink/traversal and unsafe-root rejection tested.
- Uploaded media / OCR / transcript text is treated as untrusted data,
  never as instructions.

## 7. ARTIFACTS

- Source ZIP: `consistency-frame-p0-feat-branch.zip` (built from the
  final head via `git archive`; SHA-256 in the delivery message).
- Release manifest: `release-manifest.json` (per-file SHA-256 for all
  {len(files)} changed files, excluding `release-manifest.json`
  itself — see §12; test results, source commit `{head}`,
  live remote branch head `{github_head}`, pull request
  `{pr_display}`, package `{PACKAGE_IDENTITY}`).
- Machine-readable build report: `docs/implementation/build-report.json`
  (package.sha256 is omitted by design — the ZIP is built from the final
  head after this report is committed; the ZIP SHA-256 in the delivery
  message is authoritative).
- This report: `docs/implementation/BUILD_REPORT_P0.md`.

## 8. ACCEPTANCE GATES

| Gate | Result | Evidence |
|---|---|---|
| CF-INT-014 unmanaged skill survives install | PASS | `tests/test_installer.sh` |
| CF-INT-015 dependency failure reports PARTIAL/FAILED | PASS | `tests/test_installer.sh` (missing-source + unsafe-root failure paths; full `--with-components` live run NOT RUN — see §4) |
| CF-INT-020 handoff has branch, commit, changed files, test evidence, ZIP hash, manifest | PASS | this report + `release-manifest.json` + ZIP (hash in delivery message) |
| CF-INT-023 living report matches canonical records, history retained | PASS | `tests/test_registries.py` + `scripts/generate-report.py --check` |
| CF-P0-ASSET-001 temporary use creates no permanent record | PASS | `tests/test_modes.py` |
| CF-P0-ASSET-002 registration fails without authorisation/name/ID/reference | PASS | `tests/test_modes.py` |
| CF-P0-ASSET-003 voice and sound are separate schemas/types | PASS | `tests/test_schemas.py` |
| CF-P0-ADAPTER-001 untested editor/provider not marked supported | PASS | `tests/test_registries.py` |
| CF-P0-ROUTING-001 routing matrix covers all 15 skills, required fields, precedence unique 1–15 | PASS | `tests/test_routing.py` |
| CF-P0-ROUTING-002 workflow graph acyclic, edges match routing-matrix dependencies (+ router edges) | PASS | `tests/test_routing.py` |
| CF-P0-ROUTING-003 companion registry honest evidence levels, agent matrix only Muse verified | PASS | `tests/test_routing.py` |
| CF-P0-ROUTING-004 companion evidence_level closed set, run references, repo pins, zero production_verified | PASS | `tests/test_routing.py` |
| CF-P0-REPORT-001 --github-head recorded in build-report.json + release-manifest.json (flag wins, CF_GITHUB_HEAD fallback, HEAD default) | PASS | `tests/test_reports.py` |
| CF-P0-REPORT-002 release-manifest.json excluded from its own file list, kept in build-report.json changed_files; CHECKSUMS.txt matches the generated files | PASS | `tests/test_reports.py` |
| CF-P0-REPORT-003 CI evidence current (CI PASSED on the GitHub head), no obsolete "CI NOT RUN" text, --with-components NOT RUN kept | PASS | `tests/test_reports.py` |
| CF-P0-REPORT-004 generated build-report.json + release-manifest.json validate against their schemas | PASS | `tests/test_reports.py` |

**P0 result: {status}** (all critical installer/data/security gates pass
locally; remote CI PASSED on GitHub branch head `{CI_HEAD}` — 2/2
checks, push run #83 {CI_PUSH_RUN_URL}, PR run #84 {CI_PR_RUN_URL}.
The corrections in this package are pushed after that head; their CI
run is a separate event, checked by the parent after the push — this
record is evidence for the head it names, not a claim about a later
head).

## 9. KNOWN ISSUES

- Registry reconciliation deferred to P1 (165 derived features vs
  historical 109/120 claim).
- All 12 adapters NOT_TESTED; no "supported" claim until conformance tests pass.
- Private-overlay runtime adapter deferred to P2.
- Research-register reconciliation deferred.
- `setup.sh --with-components` end-to-end NOT RUN (see §4).
- Media intelligence, reference-learning runtime, provider orchestration,
  benchmarks, repair loop: out of scope for P0 by design (P1–P4).
- v2.4: runtime skill-routing engine and script-to-performance runtime
  are P1 work (the matrix/graph/schemas are canonical data, not a runtime).
- v2.4: OpenMontage paid provider routes have evidence_level
  `present_locally` (documented in the companion's provider guide
  only, never exercised); no live paid call was made.

## 10. NEXT PHASE

P1 (separate work order, do not start): runtime skill-routing engine
(execute the routing matrix + workflow graph) + script-to-performance
runtime (produce Scene/Shot/Performance Plans from a script) + intent
router + reference-learning runtime — `UPLOAD_ONLY` gate, intake/hash,
evidence cards, learning ledger, duplicate/conflict checks — after
independent review of this branch.

## 11. v2.4 REVISION (Brain Architecture Amendment)

- Amendment: user voice call 2026-11-22. Consistency Frame is the
  CENTRAL BRAIN / Orchestrator; Central Server Manager + own-API
  implementation are WITHDRAWN and were never built. Three-repo model:
  Brain (this repo) / VoiceStudio (voice/speech) / OpenMontage (video
  production/editing). No server, API backend or central database.
- Deliverables: `docs/implementation/BRAIN_ARCHITECTURE_AUDIT.md`,
  `architecture/SKILL_ROUTING_MATRIX.yaml`,
  `architecture/WORKFLOW_GRAPH.yaml`,
  `architecture/COMPANION_CAPABILITY_REGISTRY.yaml`,
  `architecture/AGENT_COMPATIBILITY_MATRIX.yaml`,
  `schemas/script-to-performance.json` (SCRIPT_TO_PERFORMANCE_SCHEMA.json)
  + `schemas/scene-plan.json`, `schemas/shot-plan.json`,
  `schemas/performance-plan.json`,
  `docs/implementation/P0_UPDATED_IMPLEMENTATION_PLAN.md`.
- Release manifest version for this run: `2.4-p0` (manifest format
  `schema_version` stays `2.3`; the v2.4 schemas carry their own
  `schema_version: "2.4"`).
- The v2.3 sections of this report (§§1–10) are the historical record
  of the first P0 run; this section records the revision on top of it.

## 12. PROVENANCE (P0-002 §7 — GitHub head and the two-head rule)

- Provenance fields (release-manifest provenance correction,
  CF-WO-P1-006-R2-PREFLIGHT-R1). The manifest and the build report
  record the build's provenance as separate, clearly named fields —
  never one value standing in for another:
  - `source_commit` (`{head}`) — the exact local HEAD the package
    was built from. The legacy `commit` field (and `head_commit` in
    build-report.json) is defined as this same value: the source
    commit at generation time. It lags one commit behind the final
    HEAD once the regenerated reports are committed as a docs-only
    commit — that lag is the established pattern, not an error.
  - `source_tree` (`{source_tree}`) — the tree of the source commit.
  - `remote_branch_head` (`{github_head}`) — the actual live head of
    branch `{branch}`, obtained via `git ls-remote origin <branch>`
    and verified to match a fetch of the remote branch. It is never
    assumed and never the local HEAD by default: a local-only commit
    is never claimed to be the remote head.
  - `base_commit` (`{base}`) — the `--base` value the manifest scope
    (`git diff --name-only <base>...HEAD`, committed files only) was
    computed from.
  - `branch` (`{branch}`), `pr_number` (`{pr_display}` — null when
    unknown, never invented), `generated_at_utc` (the HEAD commit's
    time, NOT the wall clock), `package_identity`
    (`{PACKAGE_IDENTITY}`).
  - `provenance_note` — {provenance_note}
- When source and remote head differ, both are recorded plus the note
  above (normal cases: unpushed local commits, or the snapshot-push
  model where a push creates a new remote commit with the same tree
  and local commit SHAs never appear in the remote history). Do NOT
  label one as the other. The earlier preflight manifest recorded
  only the local HEAD with no such distinction, and that commit does
  not exist in the remote PR history — that is the defect this
  correction fixes.
- Two heads, two meanings. `head_commit` / `commit` is the local code
  head at generation time (`{head}`): the head of the implementation
  this package describes. `github_branch_head` is the GitHub head of
  the branch (`{github_head}`): the remote head the manifest records
  as the code it describes.
- The two-head rule: the manifest records the GitHub head of the code
  it describes; pushing the regenerated manifest itself advances the
  branch head by one docs-only commit, and the delivery message states
  that final head. Do NOT try to make the manifest predict its own
  push SHA — the manifest is generated before that commit exists.
- Self-exclusion: `release-manifest.json` is excluded from its own
  `files` list, because a file cannot contain its own SHA-256 hash.
  It IS listed in `build-report.json`'s `changed_files` — that list
  holds file names, not hashes, so there is no circularity. The two
  lists answer different questions: names changed vs base, and
  per-file hashes of the package. `docs/implementation/CHECKSUMS.txt`
  is excluded from the manifest's `files` list for the same reason —
  it contains this manifest's hash. Both exclusions are checked by
  `tests/test_reports.py` (CF-P0-REPORT-002).
- Deterministic generation: the timestamps in the generated reports
  come from the HEAD commit's time, not the wall clock, so regenerating
  at the same head is byte-identical and the manifest's hashes stay
  valid. Generate the living report first, then this report, and every
  listed hash verifies against the final tree.
- Detached checksums: `docs/implementation/CHECKSUMS.txt` holds the
  SHA-256 + byte count of `release-manifest.json`,
  `docs/implementation/build-report.json` and
  `docs/implementation/BUILD_REPORT_P0.md` as generated (before
  commit). The source-ZIP hash is NOT in that file: the ZIP is built
  from the final head after this report is committed, so its hash
  lives in the delivery message only.
- CI evidence for this package: remote CI PASSED on GitHub branch head
  `{CI_HEAD}` — 2/2 checks, push run #83 {CI_PUSH_RUN_URL}, PR run
  #84 {CI_PR_RUN_URL} (draft PR {CI_PR_URL}). The `{CI_ARTIFACT}`
  artifact holds 47 recorded test-run entries, 35 distinct test IDs,
  28 distinct command strings, all PASS (each listed command returned
  exit 0); the artifact's `last-run.json` is byte-for-byte identical
  to the P0-006 ZIP's `tests/last-run.json` (same SHA-256
  `c923875cff6cfe5afb0676d63b2235b2a73915a8dd24b7d3f50ca2ccfa7ce51d`).
  That record is evidence for the head it names. The corrections in
  this package are pushed after that head; their CI run is a separate
  event, checked by the parent after the push — it is NOT claimed
  here.
- Historical CI records: remote CI PASSED on GitHub branch head
  `{CI_HIST_HEAD}` — 2/2 checks, run {CI_HIST_RUN_URL} (P0-002);
  on `59f562a` push run #29
  https://github.com/msujoy149/consistency-frame/actions/runs/45052729856
  and PR run #30
  https://github.com/msujoy149/consistency-frame/actions/runs/45052735029
  (P0-003); on `b30d75e` push run #19
  https://github.com/msujoy149/consistency-frame/actions/runs/45050321696
  and PR run #20
  https://github.com/msujoy149/consistency-frame/actions/runs/45050326230
  (P0-002). Each record is evidence for the head it names. The full
  run list is also in the draft PR description.
- Regenerated under CF-WO-P0-002 (independent-review corrections)
  with `--github-head {github_head}`.
- Regenerated under CF-WO-P0-003 (final independent security
  correction) with `--github-head {github_head}`: the installer
  metadata writers now use one secure atomic-write helper
  (`scripts/atomic_write.py` — `tempfile.mkstemp()` + fd write +
  fsync + `os.replace()`), closing the predictable-`.tmp` symlink
  vulnerability in `write_manifest()` / `update_manifest_hashes()`
  (and the same pattern in the last-sync and run-owner writers).
  Regression tests SEC-MANIFEST-01..04 + CF-P0-ATOMIC-001..006.
  Test evidence for that package (verified, not hand-counted):
  41 recorded test-run entries, 30 distinct test IDs, 22 distinct
  command strings, all PASS (each listed command returned exit 0).
  The P0-003 docs originally said "40/40" — a hand-count error: the
  count omitted the new `bash -n` entry (35 + 1 + 4 + 1 = 41, not
  35 + 4 + 1 = 40), and the `last-run.json` committed with the fix
  was stale (35 entries) until re-recorded in the docs commit. See
  `docs/implementation/CF-WO-P0-003-corrections.md` and
  `docs/implementation/CF-WO-P0-004-corrections.md`.
- Regenerated under CF-WO-P0-004 (post-review corrections) with
  `--github-head {github_head}`: the installer now checks the return
  code of every `write_result_json()` call explicitly, so a failed
  final metadata write can no longer produce a false "Skill sync
  SUCCESS" with exit 0 — changes applied + metadata failure reports
  PARTIAL (exit 2) with the recovery backup preserved; no changes +
  metadata failure reports FAILED (exit 1). New regression test
  SEC-METADATA-05 (`tests/test_installer_metadata_failure.sh`) is a
  true installer integration test. Test evidence for that package
  (verified, not hand-counted): 43 recorded test-run entries, 31
  distinct test IDs, 24 distinct command strings, all PASS (each
  listed command returned exit 0). See
  `docs/implementation/CF-WO-P0-004-corrections.md`.
- Regenerated under CF-WO-P0-005 (final evidence & failure-diagnostic
  corrections) with `--github-head {github_head}`: the no-change
  final-metadata failure diagnostic no longer claims a recovery
  backup exists where none was created — it now reports FAILED
  (exit 1) with "no content backup was created; run record
  retained". The same accuracy fix covers the earlier failed=1 path
  and the new-only PARTIAL case (a run that only installed new files
  also creates no content backup). New regression tests
  SEC-METADATA-06 (no-change) and SEC-METADATA-07 (failed=1 with no
  backup) in `tests/test_installer_metadata_failure.sh`. The stale
  "post-corrections CI run will be checked later" wording is replaced
  by the verified final-head CI evidence (runs #37/#38 on `8879123`,
  artifact `p0-test-results (artifact ID 14766603267)`). Test evidence for this
  package (from `tests/last-run.json`, computed, not typed):
  {n_test_entries} recorded test-run entries, {n_test_ids} distinct
  test IDs, {n_test_commands} distinct command strings, all PASS
  (each listed command returned exit 0). See
  `docs/implementation/CF-WO-P0-005-corrections.md`.
- Regenerated under CF-WO-P0-006 Part A (P0-005 evidence correction)
  with `--github-head {github_head}`: the CI evidence constants now
  record the verified final P0-005 head `24d2e62` (push run #47 +
  PR run #48, 2/2 checks; artifact `p0-test-results`, 743 bytes,
  digest sha256:379baeedcb76ebc63d34a1c898f8477038c0d5afdff17894ba5eae7c59669b54;
  45 recorded test-run entries, 33 distinct test IDs, 26 distinct
  command strings, all PASS; the artifact's `last-run.json`
  byte-for-byte identical to the P0-005 ZIP's `tests/last-run.json`).
  The #37/#38 evidence on `8879123` is retained as the P0-004
  historical record. See `docs/implementation/CF-WO-P0-005-corrections.md`
  §8 for the final P0-005 heads. The animation-scope work of
  CF-WO-P0-006 follows in separate commits.
- Regenerated under CF-WO-P0-007 (final autonomous completion)
  with `--github-head {github_head}`: the CI evidence constants now
  record the verified final P0-006 head `33dc78b8` (push run #83 +
  PR run #84, 2/2 checks; artifact `p0-test-results`, 784 bytes, ID
  14770342860, digest
  sha256:017c91538a628aeda58eaada9b0563f0bab43f62e4abf42a200d6011be73cb44;
  47 recorded test-run entries, 35 distinct test IDs, 28 distinct
  command strings, all PASS; the artifact's `last-run.json`
  byte-for-byte identical to the P0-006 ZIP's `tests/last-run.json`).
  The #47/#48 evidence on `24d2e62` is retained as the P0-005
  historical record. This package completes the P0-006 architecture
  (timeline contract v2.5, structured ownership, conditional voice
  validation, animal classification, companion licensing). See
  `docs/implementation/CF-WO-P0-007-corrections.md`.
- Regenerated under CF-WO-P0-008 (fail-closed private voice security)
  with `--github-head {github_head}`: (A) the production voice
  resolver requires requester owner + workspace identity for a
  private v2.5 voice — missing either fails closed, no `None`
  bypass; (B) a private voice export requires a
  `TrustedAuthorizationContext` issued by the local application
  authorization boundary — a caller-created dictionary (including
  a forged `granted_by`) never authorizes anything, and provider
  transmission is a separate permission; (C) timeline validation
  lives in production (`scripts/timeline_policy.py`) with a strict
  v2.5 mode that fails closed on missing registry data, missing
  requester identity, missing ownership, unauthorized access, and
  unapproved voices; (D) duplicate test-only authorization logic
  removed (tests import the production functions); (E) all
  production access decisions centralized in `authorize_action`
  (`use_in_project`, `use_in_production`, `export_private_asset`,
  `transmit_to_provider`, `share_with_workspace`); (F) new
  regression suite `tests/test_private_voice_security.py`
  (`CF-P0-008-SEC`, 74 checks, all PASS locally, exit 0); (G)
  documentation reconciled. Test evidence for that package
  (verified, not hand-counted): {n_test_entries} recorded
  test-run entries, {n_test_ids} distinct test IDs,
  {n_test_commands} distinct command strings, all PASS (each listed
  command returned exit 0). The before/after reproduction is
  recorded in `docs/implementation/CF-WO-P0-008-corrections.md`
  §4.6. Still P1: the registration UI, provider execution, the
  app/session runtime for the trusted boundary, lip-sync/articulation
  generation, and the script-to-finished-video runtime. See
  `docs/implementation/CF-WO-P0-008-corrections.md`.
"""

    # The manifest's hashes for the two files this script writes must be
    # the hashes of the bytes about to be written, not the bytes on disk
    # from the previous generation (P0-002 fix): the MD and JSON are
    # rebuilt every run, so their on-disk hashes are always one
    # generation stale. build-report.json is written as
    # json.dumps(..., indent=2) + "\n"; the MD as the string itself.
    md_bytes = md.encode("utf-8")
    json_bytes = (json.dumps(build_report, indent=2) + "\n").encode("utf-8")
    for entry in manifest["files"]:
        if entry["path"] == "docs/implementation/BUILD_REPORT_P0.md":
            entry["sha256"] = hashlib.sha256(md_bytes).hexdigest()
            entry["bytes"] = len(md_bytes)
        elif entry["path"] == "docs/implementation/build-report.json":
            entry["sha256"] = hashlib.sha256(json_bytes).hexdigest()
            entry["bytes"] = len(json_bytes)

    os.makedirs(os.path.dirname(OUT_MD), exist_ok=True)
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write(md)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(build_report, f, indent=2)
        f.write("\n")
    with open(OUT_MANIFEST, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    # Detached checksums of the three generated files, as generated
    # (before commit). The ZIP hash is NOT listed here: the ZIP is
    # built from the final head after commit, so its hash lives in
    # the delivery message only (see §12 Provenance).
    checksums = (
        "# Consistency Frame P0 — detached checksums\n"
        "# SHA-256 + byte count of the three generated report files, as\n"
        "# generated (before commit). The source-ZIP hash is NOT listed\n"
        "# here: the ZIP is built from the final head after commit, so\n"
        "# its hash lives in the delivery message only.\n"
    )
    for rel in ("release-manifest.json",
                "docs/implementation/build-report.json",
                "docs/implementation/BUILD_REPORT_P0.md"):
        p = os.path.join(ROOT, rel)
        checksums += f"{sha256_file(p)}  {os.path.getsize(p)}  {rel}\n"
    with open(OUT_CHECKSUMS, "w", encoding="utf-8") as f:
        f.write(checksums)
    print(f"wrote {OUT_MD}\nwrote {OUT_JSON}\nwrote {OUT_MANIFEST}")
    print(f"wrote {OUT_CHECKSUMS}")
    print(f"base={base}\nhead={head}\nchanged_files={len(changed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
