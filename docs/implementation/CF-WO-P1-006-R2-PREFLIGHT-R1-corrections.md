# CF-WO-P1-006-R2-PREFLIGHT-R1 corrections

Work order CF-WO-P1-006-R2-PREFLIGHT-R1, branch
`feat/cf-p1-004-universal-production-brain`, PR #5 (open, Draft,
unmerged). Corrective round on the preflight package delivered
2026-11-28 (push `ccee2dd`, CI run #281). Seven gaps (A–G) from
the independent review, each fixed at implementation level with
passing tests. Nothing in this round approves Gate A or Gate B;
no paid call was made, no credential was read or used, no real
image/video/voice was generated, and the real I2V capability
remains NOT_TESTED. The driver still fails closed (exit 2, plan
BLOCKED, `final_mp4` null).

## §A. Monetary authorization limits (runtime-enforced)

**Gap.** The preflight authorization checked provider, model,
operation, scope, expiry, and `max_generations` — but NOT
monetary limits. A plan could be authorized with no spend cap
at all, and a displayed cost estimate is not authorization.

**Root cause.** `validate_authorization()` in
`runtime/image_to_video.py` had no monetary parameters, and the
submission path never compared planned cost against an
authorized budget.

**Fix.** `validate_authorization()` now requires five mandatory
keyword-only parameters (a `_MISSING` sentinel distinguishes
"not supplied" from a supplied value): `max_total_spend_usd`,
`max_retry_spend_usd`, `max_generated_seconds`,
`max_billable_attempts`, and `plan_hash`. Missing, malformed, or
negative limits are rejected BEFORE any provider submission.
All money arithmetic uses `decimal.Decimal` (no float rounding).
The plan hash is SHA-256 over the canonical material plan
content, so an authorization cannot be silently reused for a
materially changed plan — a changed hash fails authorization.
Semantics, now enforced in code: the total budget covers the
initial cost only, the retry budget covers the retry reserve
separately, and the worst case is their sum. At preflight
counts the approved plan was $10.75 total / $10.75 retry /
$21.50 worst; the R1 count change (§G) moves those to $13.44 /
$13.44 / $26.88 with the same semantics.

**Tests.** New suite `CF-P1-006-R2-PREFLIGHT-R1-AUTH`, 64 checks:
authorization without monetary limits rejected; a plan over the
total budget rejected before adapter submission; a retry over
its retry budget rejected; a changed plan hash cannot reuse an
old authorization; a plan within all limits passes. Existing
test fixtures were updated through an `auth_for_plan()` helper
(a draft plan's hash is the final hash, because generations
never depend on the authorization).

## §B. Persistent retry limits

**Gap.** A failed submission could be retried repeatedly under
the same shot/idempotency context; `max_generations` counted
only first attempts while paid retries were unbounded.

**Root cause.** The `SubmissionLedger` recorded submissions but
did not persist per-key attempt counts or enforce a retry
ceiling; retry policy lived in documentation only.

**Fix.** Ledger entries now carry persisted per-key `attempts`
lists; `max_attempts_per_key=2` (1 initial + 1 retry) is
enforced, with `retry-limit-exceeded` and
`retry-budget-exceeded` refusal codes. Every billable provider
submission — including retries — counts against
`max_billable_attempts` and the retry-cost ceiling. The existing
protection against resubmitting uncertain submissions is
preserved: uncertain keys never resubmit. Repeated function
calls and process restarts do not reset the retry count (the
ledger is the persistent record). Each legitimate retry is a
separate traceable attempt and cannot bypass authorization
accounting. The report's one-retry-per-shot policy is now
enforced in code.

**Tests.** Covered by the AUTH suite (64 checks): repeated
failed attempts, process/ledger reuse, attempt-limit
exhaustion, retry-budget exhaustion, uncertain submissions,
successful bounded retry behavior.

## §C. Keyframe orientation (portrait 9:16)

**Gap.** The previous implementation accepted a 1920x1080
landscape source under a generic aspect-ratio range even though
the selected output profile is portrait 9:16 (1080x1920) and
downstream clip verification expected portrait.

**Root cause.** Source-image validation used a generic
aspect-ratio range instead of the selected output profile.

**Fix.** New `validate_output_profile()`; `validate_source_image()`
takes an explicit `output_profile` (portrait 9:16, 1080x1920;
tolerance 0.005 absolute aspect difference).
`build_execution_plan()` validates each keyframe against the
profile and BLOCKS non-conforming ones before any provider
submission. There is no silent stretch, distortion, or
conversion: unsupported dimensions or aspect ratios fail before
the paid adapter is invoked, and any permitted normalization
would have to be explicit, deterministic, and tested (none is
permitted in this round).

**Tests.** New suite `CF-P1-006-R2-PREFLIGHT-R1-MEDIA`, 49
checks: valid 9:16 keyframes, landscape images, invalid
dimensions, mismatched profiles, and proof that invalid images
cause ZERO adapter submissions.

## §D. Per-shot duration

**Gap.** Per-shot durations were summed by project counting,
but execution planning used a global `duration_seconds` value —
a shot's own duration could be silently substituted.

**Root cause.** `derive_project_counts()` and
`build_execution_plan()` did not agree on the duration source.

**Fix.** Each shot's actual `visual.duration_seconds` drives
execution-plan entries, provider generation requests, per-shot
cost, total generated seconds, retry reserve, and worst-case
spend. Durations must be whole seconds in 3–15 s (the provider
enum) or the plan is BLOCKED. The global `duration_seconds`
parameter is retained but IGNORED (default now `None`) — it is
never substituted for a shot's duration. If a shot duration is
unsupported by the selected provider/model configuration, the
plan is rejected before submission. `derive_project_counts`
`clip_duration_seconds` is the shared duration only when all
shots agree, otherwise `None`. The Nadia sample shots stay 6 s;
mixed-duration behavior is proven with fixtures (including a
5-second and an 8-second case).

**Tests.** Covered by the MEDIA suite (49 checks): shots with
different durations; execution plan, generated seconds, cost,
and authorization checks all agree.

## §E. Release-manifest provenance

**Gap.** The preflight package's manifest reported commit
`df741a2841724f31bc1279ba28f6030c482adf5d`, which does not exist
in the remote PR history. Commit metadata was invented by the
generator's fallback, not read from the repository.

**Root cause.** The generators recorded a single `commit` field
whose value could be a local-only or fallback value, with no
distinction between the build source and the live remote head
and no validation against the live repository.

**Fix.** The generators (`scripts/generate-report.py`,
`scripts/generate-build-report.py`) now record separate fields:
`source_commit` (the exact local HEAD the package was built
from), `source_tree`, `remote_branch_head` (verified live via
`git ls-remote` plus fetch agreement), `base_commit`, `branch`,
`pr_number` (`--pr-number` / `CF_PR_NUMBER`, null when unknown —
never invented), `generated_at` (HEAD commit time, not the wall
clock), `package_identity`, and `provenance_note`. Legacy
`commit` = source commit and `github_branch_head` = remote head
are kept for compatibility. If build source and live PR head
differ, both are reported clearly; a local-only commit is never
labelled as the remote head. This works WITH the established
pattern that the manifest `commit` field lags one commit behind
the final HEAD (a regen that only advances timestamp/head is
discarded via `git checkout` instead of a new docs commit —
infinite regress otherwise).

**Integration fix (schema + validator).** The new fields broke
two `CF-P0-REPORT-004` checks because
`schemas/release-manifest.json` and `schemas/build-report.json`
declare `"additionalProperties": false` and lacked the new
properties. The schemas gained the new properties additively
only (`required` untouched; `generated_at_utc` also added to the
build-report schema). That exposed a second defect in the
repo's own schema validator (`scripts/validate-repo.py`):
`pr_number` is declared as a JSON Schema union type
`["integer", "null"]`, and the validator's
`type_ok.get(t, True)` raised `TypeError: unhashable type:
'list'` on the list. The validator now handles union types (a
value must match at least one member; `"null"` means the value
is `None`). Verified directly: null and 5 accepted; `"x"` and
`true` rejected.

**CI-found defect (run #282, 2026-11-28).** The validation added
for this correction asserted two things that cannot hold in CI
under the snapshot-push model, and the run failed on them (6
`test_reports.py` entries; all other jobs passed):

- `source_commit exists locally (git cat-file -e)` and
  `source_tree matches the source commit's tree`: the source
  commit (`71e2db4`) is local-only by design — the snapshot push
  creates a NEW remote commit (`75f26f1`) with the same tree and
  never pushes the local commits — so the commit object does not
  exist in the CI clone (which checks out the PR merge commit).
- `remote_branch_head matches the live remote head` and
  `provenance verifies against the live remote head`: the recorded
  head (`ccee2dd`) is a generation-time fact; the very push CI
  tests advances the live head past it (`75f26f1`), so equality
  can never hold in CI. The check as written could only pass in
  the pre-push window.

**Fix.** The validation now asserts what the model actually
guarantees: (1) the source commit's *content* is grounded by the
unconditional entry-integrity check (the manifest's file list,
generated from `source_tree`, must match the checked-out tree
file-for-file — that check passed in CI); the source commit's
object existence is verified on the author's machine and
recorded in the parent verification note, and the
`SOURCE_HEAD`/`SOURCE_TREE` pins catch a mistyped source value;
the two `cat-file` checks are removed, not weakened — their
guard moves to the entry-integrity check. (2) The live check is
ANCESTRY, not equality: the recorded head must be the live head
or an ancestor of it (`git fetch` + `git merge-base
--is-ancestor`), i.e. the push was linear from the recorded
head. `verify_manifest_provenance()` gains an `is_ancestor`
flag for this; the pure-function tamper checks (a head that is
neither live nor an ancestor) still reject. A recorded head from
another branch, or a rewritten history, still fails.

**Evidence.** New test group
`CF-P1-006-R2-PREFLIGHT-R1-MANIFEST` in `tests/test_reports.py`,
76 checks. Regenerated values at the time of the fix: source
`64095ca`, remote `ccee2dd`, base `e1571db6`, branch
`feat/cf-p1-004-universal-production-brain`, PR 5, generated_at
`2026-11-28T10:55:12Z`, package
`consistency-frame-p1-006-r2-preflight`; manifest 312 files,
`changed_files` 314. Note: `generate-report.py --check` must be
run with the same flags as the regen (`--base e1571db6… --branch
… --pr-number 5`); bare `--check` fails (pre-existing pattern).
The manifest and `docs/implementation/CHECKSUMS.txt` are
regenerated after all R1 changes and verified by manual
recompute (see §8).

## §F. Character-reference transmission contract — data URIs supported

**Gap.** The report and Gate B described element reference
images as URLs, while
`runtime/image_to_video.py::build_elements_payload()` converts
local reference files into base64 data URIs through
`keyframe_data_uri()`.

**Resolution (i): data URIs ARE supported.** Established
2026-11-28 from the official fal.ai API page for
`fal-ai/kling-video/v3/pro/image-to-video`
(https://fal.ai/models/fal-ai/kling-video/v3/pro/image-to-video/api),
§4 "Files": "Some attributes in the API accept file URLs as
input. Whenever that's the case you can pass your own URL or a
Base64 data URI." / "You can pass a Base64 data URI as a file
input." No element carve-out exists: the element image fields
(`frontal_image_url`, `reference_image_urls`) are file-URL
attributes of this endpoint, so data URIs are a supported
representation. The preflight revalidation (start_image_url is
a URL; KlingV3ComboElementInput has frontal_image_url and
reference_image_urls as URL lists; the official output example
is a GCS URL) did not contradict this — a field typed as a URL
in the schema accepts a data URI per the Files section.

**Fix.** Code behavior is unchanged (it still emits base64 data
URIs — now known-correct). `validate_fal_video_elements`
structurally accepts only public URLs or
`data:image/png|jpeg|webp;base64,…` data URIs, and refusals
never echo the value. Documentation is corrected to say data
URIs consistently: the runtime doc
(`docs/runtime/IMAGE_TO_VIDEO_RUNTIME.md`), the Gate B sheet
(table cell, "Input reference images being transmitted" section,
and the retention bullet — element references travel as data
URIs in the request body, are never uploaded to a CDN first, and
no reference file is hosted anywhere before the call). No error
message on the elements/keyframe path ever contains a data URI
or base64 blob — failures name the asset id, the local path, or
a SHA-256 prefix only.

**Tests.** New suite `CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS`, 34
checks: request-payload tests for the supported representation
(URLs and data URIs accepted; anything else refused; no secret
or blob in error output).

## §G. Story-driven visual coverage

**Gap.** The prior review rejected separate rooftop and market
establishing wides partly because there was no separate
narration line for them — a 1:1 narration-to-shot rule. That
rule also made the coverage validator reject any silent visual
shot, and it let medium shots with blurred backgrounds claim to
"establish" their locations.

**Root cause.** Two validators enforced the 1:1 rule:
`runtime/production_timeline.py::validate_dialogue_coverage`
(every line exactly one shot, every shot exactly one line) and
`runtime/vertical_production.py::_validate_shots` (every shot's
`line_id` must resolve to a script line).

**Fix.** The coverage rule is now story-driven: one narration
segment may span several shots; a shot may be silent and purely
visual when it carries a stated `visual_purpose` (establishing
wide, location reveal, cutaway, insert, reaction shot,
transition); establishing wides, location reveals, cutaways,
inserts, reaction shots, and transitions can be included when
they improve visual continuity or establish meaningful story
information; a shot is not rejected merely because it has no
unique narration sentence; shot count remains dynamic (no fixed
scene/shot/keyframe count). What stays an error: a voice line
with no shot at all, and a shot with neither a voice line nor a
stated visual purpose. Location coverage must reflect the actual
framing — a medium shot with a blurred background must NOT be
labelled as a genuine wide establishing shot. Both validators
were corrected (`_validate_shots` was found during integration:
the driver still failed on it after the dialogue-coverage fix —
see §7). The two driver comments stating the old rule were
updated to match.

**Storyboard outcome.** Both candidate wides were genuinely
needed and added: `s1w` (silent rooftop establishing wide,
opens the film — the script is dawn, per SC1) and `s4w`
(silent market establishing wide, anchors s4/s5). The old
rejections rested on the false 1:1 rule and false framing
claims (s1/s4 are medium shots that claimed to "establish"
their locations); their purposes were corrected to stop
claiming wide establishment. Final counts: **6 scenes, 10
shots, 10 keyframes, 10 clips, 60 s** (was 8/48 s); narration
lines unchanged at 8. Cost: **$13.44 total** ($1.344/shot),
retry max $13.44, worst $26.88; $10.75 is superseded (count
change, rate unchanged). Updated consistently:
`cost-plan.json/md`, `motion-prompts.md`, `shot-list.json`,
`scene-breakdown.json`, `shot-duration-plan.json`,
`location-coverage.json`, `story-coverage-report.json`,
`character-appearance-map.json`, `project.json`, plus
`script.md`, `README.md`, `assembly-config.json`,
`production-analysis.json` (SC1/SC4 shot lists, shot
directions, emotional progression, premise), and the Gate A /
Gate B sheets. The sample stays DRAFT — it is not a
user-approved script.

**Tests.** Storyboard suite 55 → **75 checks, 0 failures**:
a silent establishing shot passes coverage validation;
narration can span multiple shots; a location cannot be marked
as wide-established by a medium shot with an indistinct
background. The I2V suite's coverage check was renamed from
`dialogue-coverage-8x8` to `dialogue-coverage-story-driven`.

## §7. Integration-found defects (found while merging the five patches)

1. **Second 1:1 enforcement point.** After the dialogue-coverage
   fix, the R2 driver still failed (exit 1, no BLOCKED summary)
   because `runtime/vertical_production.py::_validate_shots`
   rejected `shots[0]` (s1w) and `shots[5]` (s4w): their
   `line_id` is `None`. Fixed with the same G rule (§G above);
   the driver now fails closed as required (exit 2, plan
   BLOCKED, `final_mp4` null, 10 shots, $13.44).
2. **Media-suite authorization failures.** The media test file's
   authorizations were built before W1's mandatory monetary
   fields existed (3 failures, run crashed at
   `mock-execute-mixed`); fixed with the same `auth_for_plan()`
   helper W1 introduced. Media suite now 49/49.
3. **Schema `additionalProperties` + validator union-type
   defects.** See §E above.
4. **Manifest staleness after integration.** The W3-regenerated
   manifest's hashes for `runtime/image_to_video.py`,
   `runtime/provider_contracts.py`, and
   `docs/runtime/IMAGE_TO_VIDEO_RUNTIME.md` went stale as
   integration changed those files; the final regen (§8) fixes
   this.
5. **Validator `check_schema` union-type crash.** After the
   `validate_instance` fix (§E), `scripts/validate-repo.py`
   crashed a second time in `check_schema` (`if t not in
   ALLOWED_TYPES` on the list type `["integer", "null"]`) —
   found by the P0-SCHEMA entry in the first full-suite run.
   Fixed by normalizing union members before the membership
   test and adding `"null"` to `ALLOWED_TYPES`. The validator
   now passes standalone.
6. **Generation-time pins go stale on regen.**
   `tests/test_reports.py` pinned the W3 regen values
   (`SOURCE_HEAD` 64095ca, `SOURCE_TREE` d85b8544,
   `MANIFEST_EXPECTED_COUNT` 312) and the "snapshot-push" note
   wording. After the R1 final regen (source 12d3910, 316
   files, diverged trees) the pins were corrected to the newly
   verified values, and the note check now accepts any of the
   generator's divergence wordings (snapshot-push when both
   heads share a tree; "unpushed" / "not the remote history"
   when the histories diverged — the R1 regen's case). The
   manifest count change (+4: three R1 test files + this
   corrections doc) is recorded in the count comment. These are
   pins on the regen's outputs, not behavior: the underlying
   never-conflated property is still asserted.
7. **CI-found validation defect (run #282).** The R1 manifest
   validation asserted live equality and local source-commit
   existence; both are impossible in CI under the snapshot-push
   model. See §E ("CI-found defect") for the full account and
   the ancestry fix. The R1 features themselves were unaffected
   (p1-006-execution and both windows jobs passed; the failure
   was confined to `test_reports.py`).

## §8. Superseded figures (do not present as current)

| Figure | Why superseded |
| --- | --- |
| $5.38 (48 s) | Rate: priced every shot at the without-elements $0.112/s rate; elements tier missed. |
| $8.06 (48 s) | Rate + audio: audio-ON without elements; the plan is audio-OFF with elements. |
| $10.75 (48 s, 8 shots) | Count: two silent establishing wides added in R1; rate unchanged ($0.224/s). |
| **Current: $13.44 (60 s, 10 shots)** | Retry max $13.44, worst case $26.88. |

## Evidence

- Suites (individual runs on the integrated tree):
  `CF-P1-006-R2-PREFLIGHT-R1-AUTH` 64/64,
  `CF-P1-006-R2-PREFLIGHT-R1-MEDIA` 49/49,
  `CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS` 34/34,
  `CF-P1-006-R2-PREFLIGHT-R1-MANIFEST` 76 checks (inside
  `tests/test_reports.py`),
  `CF-P1-006-R2-PREFLIGHT-STORYBOARD` 75/75,
  `CF-P1-006-R2-PREFLIGHT` 99/99,
  `CF-P1-006-R2-I2V` 90/90,
  `CF-P1-006-R1-CHARACTER` 69/69 (including the corrected
  line-spans-shots check).
- Full suite: **129/129 entries PASS, 0 failures** (final run,
  2026-11-28, after the FIX1 regen + pin fixes;
  `tests/last-run.json` records it). Per-suite counts verified
  individually: AUTH 64, MEDIA 49, ELEMENTS 34, MANIFEST 76,
  STORYBOARD 75, PREFLIGHT 99, I2V 90, R1-CHARACTER 69. No
  suite-wide check total is printed by `tests/run-tests.sh`, and
  several suites print failure counts only (routing, modes,
  reports, validate-repo), so no new check total is claimed
  here; the last CI-verified total at the starting HEAD was
  1,403 checks over 126 entries. Run history: run 1 — 122/129
  pass (1 P0-SCHEMA validator crash, fixed in §7 item 5; 6
  report entries, manifest staleness before the final regen);
  run 2 — 123/129 pass (6 report entries, corrections-doc
  staleness from an edit-after-regen sequencing slip, fixed by
  the post-suite regen + pin update); run 3 — 129/129 clean.
  FIX1 runs (CI #282 validation defect, §7 item 7): run 4 —
  123/129 pass (6 report entries only — AGENTS.md and this doc
  edited after regen #2, so their manifest hashes went stale;
  fixed by regen #3); run 5 — **129/129 clean** (after regen
  #3; the ancestry fix itself verified by the 76 MANIFEST
  checks passing, including the live-ancestry check against
  the live head 75f26f1).
- Driver: exit 2, plan BLOCKED, `final_mp4` null, 10 shots,
  $13.44 (verified by direct run).
- Master Prompt v4.20 md5 `d9785e89f528081dda5064a2741a0450`
  unchanged (verified at handoff).
- Forbidden words: 0 in added lines
  (verified by grep at handoff).

## Corrections to existing assertions (recorded, not weakenings)

- `tests/test_p1006_r2_image_to_video.py`: counts 8→10 shots /
  keyframes / clips, 48.0→60.0 s, $10.75→$13.44, monetary fixture
  limits to the 10-shot plan (20 billable attempts, 60 s), and
  the `shots == keyframes == clips == lines` chain split (lines
  stay 8 — narration no longer equals shot count by design).
- `tests/test_p1006_r1_character.py`: the double-mapped check
  (`CF-P1-006-R1-TIMELINE-coverage-double-mapped`) asserted the
  old 1:1 rule; corrected to
  `CF-P1-006-R1-TIMELINE-coverage-line-spans-shots`, asserting a
  line spanning two shots is allowed. The orphan-shot check
  (a shot with no line AND no purpose) is unchanged and still
  passes.
- `tests/test_reports.py` (MANIFEST group, CI #282 fix): the two
  `cat-file` checks asserted the source commit exists in the
  clone and its tree matches — impossible in CI because the
  source commit is local-only by design under snapshot-push.
  Their guard moves to the unconditional entry-integrity check
  (manifest file list vs checked-out tree), which already exists
  and passed in CI; the pins still catch a mistyped source
  value. The two live-remote checks asserted equality with the
  live head — impossible in CI because the tested push advances
  the head past the recorded generation-time value. Corrected to
  ANCESTRY (`git merge-base --is-ancestor` after fetch): the
  recorded head must be the live head or an ancestor of it. The
  anti-conflation protection is unchanged (a head that is
  neither live nor an ancestor is still rejected, and the
  tamper checks still fail it). MANIFEST check count 77 → 76.

## What is still blocked / open

- Gate A (script approval) and Gate B ($13.44 paid authorization
  + GCS public-by-link acceptance) are still pending with the
  user. No paid call, no credential, no generation.
- Retention verdict BLOCKED stands: outputs public-by-link on
  GCS; fal CDN ACL covers fal CDN v3 only, NOT GCS; ZDR
  UNCONFIRMED. Not weakened by this round.
- Real I2V execution remains NOT_TESTED.
- The P1-006 audio defect (delivered P1-006 MP4 narration
  audible only for line 1) is disclosed and untouched by this
  round; P1-006 re-render undecided.
