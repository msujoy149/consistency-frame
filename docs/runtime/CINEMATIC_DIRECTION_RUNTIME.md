# Cinematic Direction Runtime — CF-CINEMA-1.0

**Status:** Implemented as a provider-neutral production contract. It describes creative intent and quality criteria; it does not claim that an unverified media provider can execute every camera, lens, focus or colour control.

## Purpose

New photorealistic productions should opt in to `cinematography_standard: "CF-CINEMA-1.0"` on the production analysis. Legacy analyses without this field continue to validate under their existing contract. Once opted in, every shot in the validated Shot Plan must have a complete `shot_direction[].cinematic_direction` object. Missing shot direction or an incomplete object blocks production planning and task compilation.

## Required per-shot direction

The schema and `runtime/cinematic_direction.py` validate:

- **Emotional intent:** story emotion, intensity (0–10), reason the camera choice supports that beat, and intended audience effect.
- **Camera language:** movement type, motivation, start/end composition, timing, speed and easing. A static camera must have identical start/end states.
- **Lens and composition:** framing/composition, focal length (8–300 mm) and lens intent.
- **Focus:** target, behavior (`locked`, `track-subject`, `rack-pull`, `deep-focus`), rationale and explicit transition target for rack pulls.
- **Lighting:** motivated source, direction, quality, fill, rim and key-light colour temperature.
- **Colour and exposure:** named colour look, white balance, exposure strategy, highlight roll-off and shadow detail.
- **Skin and continuity:** approved skin-tone reference, hue/undertone protection, natural texture, no waxy/plastic skin or beauty filters, screen direction, eyeline axis and continuity notes.
- **Photorealism:** physically plausible motion, natural texture and image-detail guidance with provenance (`EXPLICIT_FROM_USER`, `FROM_APPROVED_PROJECT_CANON`, `INFERRED_FOR_PRODUCTION`, or `NEEDS_USER_DECISION`).

## Compilation and QC

`runtime/task_compiler.py` renders the validated fields into the image/video provider-neutral task instructions. Video acceptance checks require emotion-motivated camera movement, specified timing/speed/easing, focus behavior and rack-pull target, lens/composition, lighting/exposure/colour/skin protection and continuity. Major QC findings are raised if these criteria are not met. Image-task checks preserve the intended still composition, lighting, colour and natural skin requirements.

The runtime does not claim that a model supports a physical dolly, crane, rack focus, focal-length metadata or deterministic colour-management control merely because these fields appear in a brief. Provider capabilities must be independently evidenced. If a provider can only approximate a direction through prompts, it remains a creative instruction and must be QC-reviewed after generation.

## Production interpretation

Camera movement must be motivated by the emotional beat, not added decoratively to every shot. A push-in can increase intimacy or tension; a pull-back can reveal isolation or context; a tracking move can carry physical momentum; a deliberate static frame can preserve tension. Focus changes must direct attention between story-relevant subjects or objects and remain physically coherent. Lens, lighting and grade must support geography, time of day, character continuity and emotional tone. Skin tone is protected against global colour casts and over-processing. Cuts preserve screen direction, eyeline, prop positions and light direction unless the script intentionally changes them.

Do not use the contract to force every camera to move. A meaningful static composition is valid when its start and end states match and the emotional rationale is documented.

## Verification boundary

`tests/test_cinematic_direction.py` validates the schema, runtime, task handoff and QC acceptance criteria using fixtures only. It does not prove any current image/video model can reproduce the specified look. Real camera/focus/skin/grade quality requires a separately authorized media test, generated outputs and human QC. This runtime contract does not approve paid generation or open Gate A/B.
