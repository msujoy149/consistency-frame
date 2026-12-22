# Living Architecture Report — v2.4 P0 (Brain Architecture Amendment)

**Generated:** 2026-12-22 09:25 UTC — current R2 source/provenance addendum; inventory snapshot retained from prior canonical generation — from canonical records (`registry/*.json`,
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
**Base branch/commit:** `main` / `e1571db68ed87fb973c45960a4a3e27e09ba0d06`
**Feature branch:** `feat/cf-p1-004-universal-production-brain`
**Head commit (current R2 source):** `dbc379dd6380fc2f7485747833254165ae13b11a`
**Source commit:** `dbc379dd6380fc2f7485747833254165ae13b11a`
**Source tree (current R2 source):** `f70290a1fcd02c58444d9b1542a65371bd41b6aa`
**GitHub branch head:** `dbc379dd6380fc2f7485747833254165ae13b11a` (exact live PR head verified via GitHub API).
**Pull request:** `5` (null when unknown — never invented)
**Package identity:** `consistency-frame-p1-006-r2-preflight`
**Provenance (R2 snapshot):** source_commit and remote_branch_head both identify `dbc379dd6380fc2f7485747833254165ae13b11a`, the exact live PR head used for this snapshot; older §12 records remain historical.
**Architecture/report version:** v2.4 P0 (work order CF-WO-P0-001, revised)
**Previous report:** `docs/architecture/living-architecture-report-v2.3-p0.md` — the v2.3 baseline (retained, not rewritten).

## Inventory (generated from canonical records)

| Registry | Count |
|---|---|
| Skills (`registry/skills.json`) | 15 |
| Features (`registry/features.json`) | 173 |
| Workflows / intent modes (`registry/workflows.json`) | 13 |
| Adapters (`registry/adapters.json`) | 15 |
| JSON Schemas (`schemas/*.json`) | 39 |
| Routing matrix entries (`architecture/SKILL_ROUTING_MATRIX.yaml`) | 15 |
| Workflow graph nodes / edges (`architecture/WORKFLOW_GRAPH.yaml`) | 15 / 42 |
| Companion capabilities (`architecture/COMPANION_CAPABILITY_REGISTRY.yaml`) | 20 (3 exercised_recorded_run, 16 present_locally, 1 upstream_inspected_pinned_commit, 0 production_verified) |
| Agents in compatibility matrix (`architecture/AGENT_COMPATIBILITY_MATRIX.yaml`) | 10 (1 verified: Muse) |


### Skills

| Skill ID | Name | Path | Maturity | Sections |
|---|---|---|---|---|
| `skill-agency-advertising` | agency-advertising | skills/agency-advertising/SKILL.md | DOCUMENTED | 7 |
| `skill-character-consistency` | character-consistency | skills/character-consistency/SKILL.md | DOCUMENTED | 16 |
| `skill-cinematic-power` | cinematic-power | skills/cinematic-power/SKILL.md | DOCUMENTED | 5 |
| `skill-command-authority` | command-authority | skills/command-authority/SKILL.md | DOCUMENTED | 9 |
| `skill-emotional-performance` | emotional-performance | skills/emotional-performance/SKILL.md | DOCUMENTED | 7 |
| `skill-explainer-animation` | explainer-animation | skills/explainer-animation/SKILL.md | DOCUMENTED | 8 |
| `skill-humanized-production` | humanized-production | skills/humanized-production/SKILL.md | DOCUMENTED | 37 |
| `skill-kids-family-animation` | kids-family-animation | skills/kids-family-animation/SKILL.md | DOCUMENTED | 17 |
| `skill-language-authenticity` | language-authenticity | skills/language-authenticity/SKILL.md | DOCUMENTED | 9 |
| `skill-live-action-vfx` | live-action-vfx | skills/live-action-vfx/SKILL.md | DOCUMENTED | 7 |
| `skill-production-systems` | production-systems | skills/production-systems/SKILL.md | DOCUMENTED | 12 |
| `skill-realistic-person` | realistic-person | skills/realistic-person/SKILL.md | DOCUMENTED | 8 |
| `skill-resource-management` | resource-management | skills/resource-management/SKILL.md | DOCUMENTED | 9 |
| `skill-video-regeneration` | video-regeneration | skills/video-regeneration/SKILL.md | DOCUMENTED | 9 |
| `skill-voice-consistency` | voice-consistency | skills/voice-consistency/SKILL.md | DOCUMENTED | 13 |

All 15 skills are maturity `DOCUMENTED`: guidance exists in the skill
files. None is `TESTED` or `PRODUCTION_VERIFIED` as a skill in P0 —
P0 tests validate frontmatter, registries, schemas and the installer,
not the creative content of each skill.

### Features

`173` features, one per `##` section of each canonical
skill file, derived by `scripts/generate-registries.py`.

**Reconciliation note (open):** the historical claim in the README and
`docs/01` is 109 distinct systems / 120 numbered entries. That claim
uses a different counting unit and is preserved in
`registry/features.json` under `legacy_counts` as
`historical-claim-not-machine-derived`. The P0 registry count (165) must
not be presented as equal to 109/120. Reconciling the two counts is
deferred P1 work.

### Workflows / intent modes

`13` modes (`UPLOAD_ONLY`, `TEMPORARY_ASSET_USE`,
`PROJECT_CONSISTENCY`, `REGISTER_CHARACTER`, `REGISTER_VOICE_PROFILE`,
`REGISTER_SOUND_ASSET`, `GENERATE_FROM_SCRIPT`, `EDIT_EXISTING_MEDIA`,
`REFERENCE_REVIEW`, `REFERENCE_LEARN_AND_UPDATE`, `VIDEO_QC`,
`REMAKE_OR_TRANSFORM`, `REPORT_UPDATE_ONLY`). Full contracts in
`architecture/intent-modes.yaml`; enforcement in
`scripts/asset_policy.py`.

### Adapters / capability truth

| Adapter | Integration | Native skill install | Conformance | Status |
|---|---|---|---|---|
| Muse (Meta) | PACKAGED | UNSUPPORTED | VERIFIED | verified |
| Claude Code | NATIVE | NOT_TESTED | NOT_TESTED | untested |
| Codex | NATIVE | NOT_TESTED | NOT_TESTED | untested |
| Gemini CLI | NATIVE | NOT_TESTED | NOT_TESTED | untested |
| Antigravity | PACKAGED | NOT_TESTED | NOT_TESTED | untested |
| ChatGPT | PACKAGED | NOT_TESTED | NOT_TESTED | untested |
| Claude | PACKAGED | NOT_TESTED | NOT_TESTED | untested |
| Cursor | PACKAGED | NOT_TESTED | NOT_TESTED | untested |
| GitHub Copilot | PACKAGED | NOT_TESTED | NOT_TESTED | untested |
| OpenCode | NATIVE | NOT_TESTED | NOT_TESTED | untested |
| VoiceStudio (bundled component) | HOST_RUNTIME | NOT_TESTED | NOT_TESTED | untested |
| OpenMontage (bundled component) | HOST_RUNTIME | NOT_TESTED | VERIFIED | verified |
| FFmpeg / ffprobe | HOST_RUNTIME | NOT_TESTED | VERIFIED | verified |
| OpenTimelineIO | LIMITED | NOT_TESTED | NOT_TESTED | untested |
| Adobe Premiere Pro (UXP) | LIMITED | NOT_TESTED | NOT_TESTED | untested |

**No adapter is marked supported in P0.** A capability is supported
only after a real conformance test passes; every adapter above is
`untested` (conformance `NOT_TESTED`) or `planned`. In particular:
Muse is a knowledge pack, not a native skill install; OpenTimelineIO
is an editorial-interchange candidate, not a renderer; FFmpeg binary
presence is not a conformance test.

## Changes in P0 (since base `e1571db68ed87fb973c45960a4a3e27e09ba0d06`)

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
.gitattributes
.github/workflows/p0-ci.yml
.gitignore
AGENTS.md
CHANGELOG.md
README.md
architecture/AGENT_COMPATIBILITY_MATRIX.yaml
architecture/COMPANION_CAPABILITY_REGISTRY.yaml
architecture/SKILL_ROUTING_MATRIX.yaml
architecture/WORKFLOW_GRAPH.yaml
architecture/audio-delivery-profiles.json
architecture/intent-modes.yaml
architecture/platform-capabilities.md
characters/README.md
docs/01-production-systems.md
docs/02-extended-systems.md
docs/04-additional-systems.md
docs/05-humanization-systems.md
docs/06-installation.md
docs/07-character-registry.md
docs/08-agency-advertising.md
docs/09-video-regeneration.md
docs/15-realistic-person.md
docs/17-command-authority.md
docs/19-audio-delivery-profiles.md
docs/architecture/ANIMATION_SCOPE_AND_PRODUCTION_MODES.md
docs/architecture/living-architecture-report-v2.3-p0.md
docs/architecture/living-architecture-report-v2.4-p0.md
docs/implementation/BRAIN_ARCHITECTURE_AUDIT.md
docs/implementation/BUILD_REPORT_P0.md
docs/implementation/CF-WO-P0-001-plan.md
docs/implementation/CF-WO-P0-002-corrections.md
docs/implementation/CF-WO-P0-003-corrections.md
docs/implementation/CF-WO-P0-004-corrections.md
docs/implementation/CF-WO-P0-005-corrections.md
docs/implementation/CF-WO-P0-006-corrections.md
docs/implementation/CF-WO-P0-007-corrections.md
docs/implementation/CF-WO-P0-008-corrections.md
docs/implementation/CF-WO-P0-009-corrections.md
docs/implementation/CF-WO-P0-010-corrections.md
docs/implementation/CF-WO-P0-011-corrections.md
docs/implementation/CF-WO-P0-012-corrections.md
docs/implementation/CF-WO-P0-014-corrections.md
docs/implementation/CF-WO-P0-015-corrections.md
docs/implementation/CF-WO-P1-001-corrections.md
docs/implementation/CF-WO-P1-002-corrections.md
docs/implementation/CF-WO-P1-003-corrections.md
docs/implementation/CF-WO-P1-004-corrections.md
docs/implementation/CF-WO-P1-005-corrections.md
docs/implementation/CF-WO-P1-006-R1-corrections.md
docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-R1-corrections.md
docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-corrections.md
docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-gate-a-checklist.md
docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-gate-b-authorization.md
docs/implementation/CF-WO-P1-006-R2-PREFLIGHT-retention-assessment.md
docs/implementation/CF-WO-P1-006-R2-authorization-request.md
docs/implementation/CF-WO-P1-006-R2-corrections.md
docs/implementation/CF-WO-P1-006-corrections.md
docs/implementation/CHECKSUMS.txt
docs/implementation/P0_UPDATED_IMPLEMENTATION_PLAN.md
docs/implementation/build-report.json
docs/runtime/CHARACTER_CONSISTENCY_RUNTIME.md
docs/runtime/IDENTITY_RESOLUTION_RUNTIME.md
docs/runtime/IMAGE_TO_VIDEO_RUNTIME.md
docs/runtime/LOCAL_SESSION_AND_TRUST_BOUNDARY.md
docs/runtime/MEDIA_EXECUTION_RUNTIME.md
docs/runtime/PRODUCTION_ORCHESTRATOR_RUNTIME.md
docs/runtime/PROVIDER_ADAPTERS.md
docs/runtime/SCRIPT_TO_PERFORMANCE_RUNTIME.md
docs/runtime/SKILL_ROUTING_RUNTIME.md
docs/runtime/VERTICAL_PRODUCTION_RUNTIME.md
evidence/p1005/ci-263-windows-failure-note.md
evidence/p1005/gap-map.md
evidence/p1005/local-execution-evidence.md
evidence/p1005/vs-headers.txt
examples/p1006-r1-character-consistency/README.md
examples/p1006-r1-character-consistency/assembly-config.json
examples/p1006-r1-character-consistency/character-bible.json
examples/p1006-r1-character-consistency/production-analysis.json
examples/p1006-r1-character-consistency/project.json
examples/p1006-r1-character-consistency/script.md
examples/p1006-r1-character-consistency/shot-list.json
examples/p1006-r1-character-consistency/sound-plan.json
examples/p1006-r1-character-consistency/voice-config.json
examples/p1006-r2-photorealistic-image-to-video/README.md
examples/p1006-r2-photorealistic-image-to-video/assembly-config.json
examples/p1006-r2-photorealistic-image-to-video/character-appearance-map.json
examples/p1006-r2-photorealistic-image-to-video/character-bible.json
examples/p1006-r2-photorealistic-image-to-video/cost-plan.json
examples/p1006-r2-photorealistic-image-to-video/cost-plan.md
examples/p1006-r2-photorealistic-image-to-video/location-coverage.json
examples/p1006-r2-photorealistic-image-to-video/motion-prompts.md
examples/p1006-r2-photorealistic-image-to-video/production-analysis.json
examples/p1006-r2-photorealistic-image-to-video/project.json
examples/p1006-r2-photorealistic-image-to-video/scene-breakdown.json
examples/p1006-r2-photorealistic-image-to-video/script-breakdown.md
examples/p1006-r2-photorealistic-image-to-video/script.md
examples/p1006-r2-photorealistic-image-to-video/shot-duration-plan.json
examples/p1006-r2-photorealistic-image-to-video/shot-list.json
examples/p1006-r2-photorealistic-image-to-video/sound-plan.json
examples/p1006-r2-photorealistic-image-to-video/story-coverage-report.json
examples/p1006-r2-photorealistic-image-to-video/voice-config.json
examples/p1006-vertical-explainer/README.md
examples/p1006-vertical-explainer/assembly-config.json
examples/p1006-vertical-explainer/production-analysis.json
examples/p1006-vertical-explainer/project.json
examples/p1006-vertical-explainer/script.md
examples/p1006-vertical-explainer/shot-list.json
examples/p1006-vertical-explainer/sound-plan.json
examples/p1006-vertical-explainer/voice-config.json
registry/adapters.json
registry/features.json
registry/providers.json
registry/routing-catalog.json
registry/skills.json
registry/workflows.json
release-manifest.json
runtime/__init__.py
runtime/authorization.py
runtime/character_consistency.py
runtime/execution_orchestrator.py
runtime/identity_resolution.py
runtime/image_to_video.py
runtime/local_session.py
runtime/media_adapters.py
runtime/media_execution.py
runtime/production_assets.py
runtime/production_audio.py
runtime/production_delivery.py
runtime/production_orchestrator.py
runtime/production_qc.py
runtime/production_store.py
runtime/production_timeline.py
runtime/production_voice.py
runtime/provider_contracts.py
runtime/provider_url_policy.py
runtime/script_to_performance.py
runtime/skill_router.py
runtime/task_compiler.py
runtime/timeline_delivery.py
runtime/vertical_production.py
schemas/README.md
schemas/approval.json
schemas/build-report.json
schemas/character-design-proposal.json
schemas/character-identity.json
schemas/character-registration.json
schemas/character.json
schemas/episode-state.json
schemas/evidence.json
schemas/execution-record.json
schemas/gate-state.json
schemas/human-review-handoff.json
schemas/identity-selection-policy.json
schemas/identity-snapshot.json
schemas/image-to-video-job.json
schemas/installer-result.json
schemas/intake-job.json
schemas/location.json
schemas/performance-plan.json
schemas/production-analysis.json
schemas/production-profile.json
schemas/project.json
schemas/prop.json
schemas/provider-capability.json
schemas/reference-learning.json
schemas/reference-review.json
schemas/release-manifest.json
schemas/scene-plan.json
schemas/script-contract.json
schemas/script-to-performance.json
schemas/shot-plan.json
schemas/skill-routing-plan.json
schemas/skill-routing-request.json
schemas/sound-asset.json
schemas/story-bible.json
schemas/task-packet.json
schemas/timeline-manifest.json
schemas/visual-style-profile.json
schemas/voice-profile.json
schemas/wardrobe.json
scripts/asset_policy.py
scripts/atomic_write.py
scripts/generate-build-report.py
scripts/generate-registries.py
scripts/generate-report.py
scripts/generate-routing-catalog.py
scripts/run-p1006-r1-character-render.py
scripts/run-p1006-r2-photorealistic-render.py
scripts/run-p1006-reference-render.py
scripts/sync-skills.sh
scripts/timeline_policy.py
scripts/validate-repo.py
setup.sh
skills/agency-advertising/SKILL.md
skills/character-consistency/SKILL.md
skills/cinematic-power/SKILL.md
skills/command-authority/SKILL.md
skills/emotional-performance/SKILL.md
skills/explainer-animation/SKILL.md
skills/humanized-production/SKILL.md
skills/kids-family-animation/SKILL.md
skills/language-authenticity/SKILL.md
skills/live-action-vfx/SKILL.md
skills/production-systems/SKILL.md
skills/realistic-person/SKILL.md
skills/video-regeneration/SKILL.md
skills/voice-consistency/SKILL.md
tests/fixtures/character-design-proposal-fisherman-approved.json
tests/fixtures/character-design-proposal-fisherman.json
tests/fixtures/character-extended-valid.json
tests/fixtures/character-registration-bird-valid.json
tests/fixtures/character-registration-invalid-duplicate-id.json
tests/fixtures/character-registration-invalid-missing-id.json
tests/fixtures/character-registration-valid-bird.json
tests/fixtures/character-registration-valid-human.json
tests/fixtures/character-registration-valid.json
tests/fixtures/character-valid-v25-animal.json
tests/fixtures/character-valid.json
tests/fixtures/identity-registry.json
tests/fixtures/identity-voice-registry.json
tests/fixtures/intake-temporary.json
tests/fixtures/performance-plan-bird.json
tests/fixtures/performance-plan-human.json
tests/fixtures/performance-plan-invalid-bird-human-lips.json
tests/fixtures/performance-plan-two-person.json
tests/fixtures/performance-plan-valid-bird.json
tests/fixtures/performance-plan-valid.json
tests/fixtures/production-analysis-long.json
tests/fixtures/production-analysis-missing-character.json
tests/fixtures/production-analysis-short.json
tests/fixtures/production-profile-invalid-animation-type.json
tests/fixtures/production-profile-invalid-digital-human-live-action.json
tests/fixtures/production-profile-reference-video.json
tests/fixtures/production-profile-script-only.json
tests/fixtures/production-profile-valid-digital-human.json
tests/fixtures/qc-report-test.json
tests/fixtures/registration-invitation.json
tests/fixtures/routing-profile-s1-explainer-2d.json
tests/fixtures/routing-profile-s2-stylized-3d.json
tests/fixtures/routing-profile-s4-human-bird.json
tests/fixtures/routing-profile-s5-live-action-creature.json
tests/fixtures/routing-profile-s6-real-animal.json
tests/fixtures/routing-profile-s7-video-to-video.json
tests/fixtures/routing-profile-s8-photorealistic-explainer.json
tests/fixtures/scene-plan-two-person.json
tests/fixtures/scene-plan-valid-human-bird.json
tests/fixtures/scene-plan-valid.json
tests/fixtures/script-to-performance-binding.json
tests/fixtures/script-to-performance-valid-bindings.json
tests/fixtures/script-to-performance-valid.json
tests/fixtures/shot-plan-directed.json
tests/fixtures/shot-plan-valid-human-bird.json
tests/fixtures/shot-plan-valid.json
tests/fixtures/sound-asset-valid.json
tests/fixtures/temporary-asset-use.json
tests/fixtures/timeline-valid-v23.json
tests/fixtures/timeline-valid-v25-multicharacter.json
tests/fixtures/visual-style-profile-valid.json
tests/fixtures/voice-kinds-test.json
tests/fixtures/voice-profile-ai-generated.json
tests/fixtures/voice-profile-user-recording.json
tests/fixtures/voice-profile-valid-ai-generated.json
tests/fixtures/voice-profile-valid-user-recorded.json
tests/fixtures/voice-profile-valid.json
tests/last-run.json
tests/run-tests.sh
tests/test_atomic_write.py
tests/test_character_registration.py
tests/test_e2e_local.py
tests/test_ffmpeg_adapter.py
tests/test_identity_resolution.py
tests/test_installer.sh
tests/test_installer_manifest_security.sh
tests/test_installer_metadata_failure.sh
tests/test_installer_security.sh
tests/test_installer_status.sh
tests/test_local_session_runtime.py
tests/test_media_adapters.py
tests/test_media_execution.py
tests/test_modes.py
tests/test_muse_adapter_conformance.py
tests/test_p1006_assembly.py
tests/test_p1006_assets.py
tests/test_p1006_audio.py
tests/test_p1006_delivery.py
tests/test_p1006_e2e.py
tests/test_p1006_project.py
tests/test_p1006_r1_character.py
tests/test_p1006_r2_image_to_video.py
tests/test_p1006_r2_preflight.py
tests/test_p1006_r2_preflight_r1_auth.py
tests/test_p1006_r2_preflight_r1_elements.py
tests/test_p1006_r2_preflight_r1_media.py
tests/test_p1006_r2_preflight_storyboard.py
tests/test_p1006_timeline.py
tests/test_p1006_voice.py
tests/test_performance_semantics.py
tests/test_private_overlay.py
tests/test_private_voice_security.py
tests/test_production_analysis.py
tests/test_production_direction.py
tests/test_production_orchestrator.py
tests/test_production_store.py
tests/test_provider_contracts.py
tests/test_provider_url_security.py
tests/test_registries.py
tests/test_reports.py
tests/test_routing.py
tests/test_schemas.py
tests/test_script_to_performance_runtime.py
tests/test_session_authorization.py
tests/test_skill_router.py
tests/test_task_compiler.py
tests/test_timeline_delivery.py
tests/test_timeline_geometry.py
tests/test_timeline_manifest.py
tests/test_voicestudio_controls.py
```

## Tests and CI evidence — status: PASS

- `P0-SHELL` — bash -n scripts/sync-skills.sh — **PASS** (exit 0)
- `P0-SHELL` — bash -n setup.sh — **PASS** (exit 0)
- `P0-SHELL` — bash -n tests/test_installer.sh — **PASS** (exit 0)
- `P0-SHELL` — bash -n tests/test_installer_security.sh — **PASS** (exit 0)
- `P0-SHELL` — bash -n tests/test_installer_manifest_security.sh — **PASS** (exit 0)
- `P0-SHELL` — bash -n tests/test_installer_metadata_failure.sh — **PASS** (exit 0)
- `P0-SHELL` — bash -n tests/test_installer_status.sh — **PASS** (exit 0)
- `P0-SHELL` — bash -n tests/run-tests.sh — **PASS** (exit 0)
- `P0-SCHEMA` — python3 scripts/validate-repo.py — **PASS** (exit 0)
- `CF-INT-023` — python3 scripts/generate-registries.py --check — **PASS** (exit 0)
- `CF-P1-002-CATALOG` — python3 scripts/generate-routing-catalog.py --check — **PASS** (exit 0)
- `P0-SCHEMA` — python3 tests/test_schemas.py — **PASS** (exit 0)
- `P0-ROUTING` — python3 tests/test_routing.py — **PASS** (exit 0)
- `CF-P0-ROUTING-001` — python3 tests/test_routing.py — **PASS** (exit 0)
- `CF-P0-ROUTING-002` — python3 tests/test_routing.py — **PASS** (exit 0)
- `CF-P0-ROUTING-003` — python3 tests/test_routing.py — **PASS** (exit 0)
- `CF-INT-023` — python3 tests/test_registries.py — **PASS** (exit 0)
- `CF-P0-ASSET-001` — python3 tests/test_modes.py — **PASS** (exit 0)
- `CF-P0-ASSET-002` — python3 tests/test_modes.py — **PASS** (exit 0)
- `CF-P0-ASSET-003` — python3 tests/test_modes.py — **PASS** (exit 0)
- `CF-P0-LEARN-001` — python3 tests/test_modes.py — **PASS** (exit 0)
- `CF-P0-LEARN-001` — python3 tests/test_schemas.py — **PASS** (exit 0)
- `CF-P0-PERF-001` — python3 tests/test_performance_semantics.py — **PASS** (exit 0)
- `CF-P0-PERF-002` — python3 tests/test_performance_semantics.py — **PASS** (exit 0)
- `CF-P0-PERF-003` — python3 tests/test_performance_semantics.py — **PASS** (exit 0)
- `CF-P0-PERF-004` — python3 tests/test_performance_semantics.py — **PASS** (exit 0)
- `CF-P0-PERF-005` — python3 tests/test_performance_semantics.py — **PASS** (exit 0)
- `P0-PRIVACY` — python3 tests/test_private_overlay.py — **PASS** (exit 0)
- `CF-P0-006-AC-REG` — python3 tests/test_character_registration.py — **PASS** (exit 0)
- `CF-P0-006-AC-DIR` — python3 tests/test_production_direction.py — **PASS** (exit 0)
- `CF-P0-007-AC-TIMELINE` — python3 tests/test_timeline_manifest.py — **PASS** (exit 0)
- `CF-P0-008-SEC` — python3 tests/test_private_voice_security.py — **PASS** (exit 0)
- `CF-INT-014` — bash tests/test_installer.sh — **PASS** (exit 0)
- `CF-INT-015` — bash tests/test_installer.sh — **PASS** (exit 0)
- `CF-INT-015` — bash tests/test_installer_security.sh — **PASS** (exit 0)
- `CF-P0-SEC-MANIFEST-01` — bash tests/test_installer_manifest_security.sh — **PASS** (exit 0)
- `CF-P0-SEC-MANIFEST-02` — bash tests/test_installer_manifest_security.sh — **PASS** (exit 0)
- `CF-P0-SEC-MANIFEST-03` — bash tests/test_installer_manifest_security.sh — **PASS** (exit 0)
- `CF-P0-SEC-MANIFEST-04` — bash tests/test_installer_manifest_security.sh — **PASS** (exit 0)
- `CF-P0-SEC-METADATA-05` — bash tests/test_installer_metadata_failure.sh — **PASS** (exit 0)
- `CF-P0-SEC-METADATA-06` — bash tests/test_installer_metadata_failure.sh no-change — **PASS** (exit 0)
- `CF-P0-SEC-METADATA-07` — bash tests/test_installer_metadata_failure.sh failed-no-backup — **PASS** (exit 0)
- `CF-P0-014-INST` — bash tests/test_installer_status.sh — **PASS** (exit 0)
- `CF-P0-014-PIN` — bash tests/test_installer_status.sh — **PASS** (exit 0)
- `CF-P0-015-WT` — bash tests/test_installer_status.sh — **PASS** (exit 0)
- `CF-P1-001-SESSION` — python3 tests/test_local_session_runtime.py — **PASS** (exit 0)
- `CF-P1-001-AUTHZ` — python3 tests/test_session_authorization.py — **PASS** (exit 0)
- `CF-P0-ATOMIC-001` — python3 tests/test_atomic_write.py — **PASS** (exit 0)
- `CF-P1-002-CATALOG` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-SCHEMA` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-ROUTING` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-CONFLICTS` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-MODES` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-PLAN` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-SECURITY` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-R1-SCOPE` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-R1-SCHEMA` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-R1-HANDOFF` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-002-R1-CATALOG` — python3 tests/test_skill_router.py — **PASS** (exit 0)
- `CF-P1-003-SESSION-ROUTING` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-SCRIPT` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-PLANS` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-DIALOGUE` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-XREF` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-DETERMINISM` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-NULL156` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R1-BUNDLE-SHAPE` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R1-FAIL-CLOSED` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R1-DIALOGUE-META` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-SCRIPT` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-PROFILE` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-SCENE` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-SHOT` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-PERFORMANCE` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-EDITING` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-BINDINGS` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-003-R2-BUNDLE` — python3 tests/test_script_to_performance_runtime.py — **PASS** (exit 0)
- `CF-P1-004-ANALYSIS` — python3 tests/test_production_analysis.py — **PASS** (exit 0)
- `CF-P1-004-ORCHESTRATOR` — python3 tests/test_production_orchestrator.py — **PASS** (exit 0)
- `CF-P1-004-COMPILER` — python3 tests/test_task_compiler.py — **PASS** (exit 0)
- `CF-P1-004-R1-STORE` — python3 tests/test_production_store.py — **PASS** (exit 0)
- `CF-P1-004-R1-ADAPTER` — python3 tests/test_muse_adapter_conformance.py — **PASS** (exit 0)
- `CF-P1-004-R1-IDENTITY-RESOLUTION` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-IDENTITY-POLICY` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-IDENTITY-BINDING` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-IDENTITY-VOICE` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-IDENTITY-E2E` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-IDENTITY-NEWONLY` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-IDENTITY-PRIVACY` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-F1-UNIFIED` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-F1-SELECTION` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-F1-NEWONLY-ADVERSARIAL` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-F1-MULTI` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-F1-LONGSHORT` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-004-R1-F1-PERSISTENT` — python3 tests/test_identity_resolution.py — **PASS** (exit 0)
- `CF-P1-005-EXECUTION` — python3 tests/test_media_execution.py — **PASS** (exit 0)
- `CF-P1-005-FFMPEG` — python3 tests/test_ffmpeg_adapter.py — **PASS** (exit 0)
- `CF-P1-005-ADAPTERS` — python3 tests/test_media_adapters.py — **PASS** (exit 0)
- `CF-P1-005-DELIVERY` — python3 tests/test_timeline_delivery.py — **PASS** (exit 0)
- `CF-P1-005-R4-SEC` — python3 tests/test_provider_url_security.py — **PASS** (exit 0)
- `CF-P1-005-R4-CONTRACTS` — python3 tests/test_provider_contracts.py — **PASS** (exit 0)
- `CF-P1-005-R4-GEOMETRY` — python3 tests/test_timeline_geometry.py — **PASS** (exit 0)
- `CF-P1-005-R4-VOICE` — python3 tests/test_voicestudio_controls.py — **PASS** (exit 0)
- `CF-P1-005-R4-E2E` — python3 tests/test_e2e_local.py — **PASS** (exit 0)
- `CF-P1-006-PROJECT` — python3 tests/test_p1006_project.py — **PASS** (exit 0)
- `CF-P1-006-ASSETS` — python3 tests/test_p1006_assets.py — **PASS** (exit 0)
- `CF-P1-006-VOICE` — python3 tests/test_p1006_voice.py — **PASS** (exit 0)
- `CF-P1-006-AUDIO` — python3 tests/test_p1006_audio.py — **PASS** (exit 0)
- `CF-P1-006-TIMELINE` — python3 tests/test_p1006_timeline.py — **PASS** (exit 0)
- `CF-P1-006-ASSEMBLY` — python3 tests/test_p1006_assembly.py — **PASS** (exit 0)
- `CF-P1-006-QC-DELIVERY` — python3 tests/test_p1006_delivery.py — **PASS** (exit 0)
- `CF-P1-006-E2E` — python3 tests/test_p1006_e2e.py — **PASS** (exit 0)
- `CF-P1-006-R1-CHARACTER` — python3 tests/test_p1006_r1_character.py — **PASS** (exit 0)
- `CF-P1-006-R2-I2V` — python3 tests/test_p1006_r2_image_to_video.py — **PASS** (exit 0)
- `CF-P1-006-R2-PREFLIGHT` — python3 tests/test_p1006_r2_preflight.py — **PASS** (exit 0)
- `CF-P1-006-R2-PREFLIGHT-STORYBOARD` — python3 tests/test_p1006_r2_preflight_storyboard.py — **PASS** (exit 0)
- `CF-P1-006-R2-PREFLIGHT-R1-AUTH` — python3 tests/test_p1006_r2_preflight_r1_auth.py — **PASS** (exit 0)
- `CF-P1-006-R2-PREFLIGHT-R1-MEDIA` — python3 tests/test_p1006_r2_preflight_r1_media.py — **PASS** (exit 0)
- `CF-P1-006-R2-PREFLIGHT-R1-ELEMENTS` — python3 tests/test_p1006_r2_preflight_r1_elements.py — **PASS** (exit 0)
- `P0-DIFF-CHECK` — git diff --check — **PASS** (exit 0)
- `CF-P0-REPORT-001` — python3 tests/test_reports.py — **PASS** (exit 0)
- `CF-P0-REPORT-002` — python3 tests/test_reports.py — **PASS** (exit 0)
- `CF-P0-REPORT-003` — python3 tests/test_reports.py — **PASS** (exit 0)
- `CF-P0-REPORT-004` — python3 tests/test_reports.py — **PASS** (exit 0)
- `CF-P0-REPORT-005` — python3 tests/test_reports.py — **PASS** (exit 0)
- `CF-P1-003-R2-MANIFEST` — python3 tests/test_reports.py — **PASS** (exit 0)
- `CF-INT-023` — python3 scripts/generate-report.py — **PASS** (exit 0)
- `CF-INT-023` — python3 scripts/generate-report.py --check — **PASS** (exit 0)
- `CF-P0-ROUTING-004` — python3 tests/test_routing.py — **PASS** (exit 0)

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

- Live repo verified: 2026-11-22 (base `e1571db68ed87fb973c45960a4a3e27e09ba0d06`).
- Handoff package read: 2026-11-22 (all Markdown files + both DOCX
  text-extracted; ZIP snapshot identical to live `main` for tracked files).
- Report generated: 2026-11-28 18:29 UTC.


## Current delivery addendum — CF-WO-P1-006-R2-PREFLIGHT-R2

Current source commit and remote branch head are both `dbc379dd6380fc2f7485747833254165ae13b11a` (tree `f70290a1fcd02c58444d9b1542a65371bd41b6aa`). The cinematic-direction contract and executor authorization controls are detailed in `docs/runtime/CINEMATIC_DIRECTION_RUNTIME.md` and `docs/runtime/IMAGE_TO_VIDEO_RUNTIME.md`. Inventory counts above remain the last canonical registry snapshot and are not silently recomputed by this addendum.
