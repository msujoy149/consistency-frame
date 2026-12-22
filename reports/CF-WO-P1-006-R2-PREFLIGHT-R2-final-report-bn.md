# CF-WO-P1-006-R2-PREFLIGHT-R2 — সমাপ্তি প্রতিবেদন

**তারিখ:** ২২ ডিসেম্বর ২০২৬  
**Repository:** `msujoy149/consistency-frame`  
**PR:** [#5](https://github.com/msujoy149/consistency-frame/pull/5)  
**Branch:** `feat/cf-p1-004-universal-production-brain`  
**শুরুর PR head:** `a4651bb73881de665ef2e36ba684f94a174b6f52`  
**Base:** `b32a4df4d0a703614924f1ad00b871ed8c0218b0`

## 1. নির্বাহী সারাংশ

R1-এর implementation ও report পর্যালোচনার পর সবচেয়ে গুরুতর ত্রুটি ছিল executor-এর authorization boundary। পুরোনো অনুমোদন ব্যবহার করে READY plan-এর prompt ও cost বদলালে mock adapter-এ submission ঘটছিল। একইসঙ্গে per-shot estimate ও total budget-এর মধ্যে rounding mismatch, concurrent submission-এর আগে durable reservation না থাকা, ছয়টি পৃথক narration clip final mix-এ থাকার যথেষ্ট regression evidence না থাকা, এবং প্রতিটি shot-এর জন্য emotion-driven cinematography contract অনুপস্থিত ছিল।

এই R2 correction-এ runtime, schema, task compiler, audio regression tests, retention/privacy docs ও CI registration পরিবর্তন করা হয়েছে। ২০টি targeted test suite-এ **১,৭৩১টি check PASS** হয়েছে। অতিরিক্ত repo validation, schema validation, registry check, routing catalog check ও Python compilation-ও PASS। তবে assembly এবং R1 character suite এই execution environment-এ timeout করেছে; সেগুলোকে PASS বলা হয়নি। পূর্ণ CI result দরকার।

**Production-ready / paid-generation-ready ঘোষণা করা হচ্ছে না।** Gate A ও Gate B অনুমোদিত নয়; public-by-link GCS output এবং real provider/media validation এখনও blocker।

## 2. পরিবর্তনসমূহ

### A. Executor-level authorization ও plan integrity

- `execute_i2v_plan()`-এ independently supplied authorization বাধ্যতামূলক করা হয়েছে; শুধু `READY` status যথেষ্ট নয়।
- Provider, model, operation, output profile, scope, shot count, per-shot duration, request options, audio setting, cost এবং plan identity পুনরায় যাচাই হয়।
- প্রতি shot submit করার ঠিক আগে canonical plan hash এবং authorization fingerprint পুনরায় যাচাই করা হয়।
- Canonical hash-এ prompt, keyframe content hash, character element-reference content hash, output geometry/profile, duration, audio, pricing tier, request options ও অন্যান্য billable inputs যুক্ত হয়েছে।
- Public `submit_i2v_generation()` direct paid submission path বন্ধ করে; executor-controlled path ব্যবহার করতে হয়।
- Cost calculation mill precision-এ রাখা হয়েছে; USD value কমিয়ে round করে authorization পাশ করানো যাবে না।
- Authorization fingerprint trust-boundary check; এটি digital signature নয়। Approved authorization object কে তৈরি/অনুমোদন করেছে, সেই trust lifecycle-এর জন্য আলাদা owner-facing approval/signature mechanism এখনও দরকার।

### B. Persistent, concurrent-safe attempt reservation

- Provider call-এর আগে persistent ledger-এ spend ও attempt reservation লেখা হয়।
- Thread এবং process-level lock, reload-before-write এবং atomic replace ব্যবহার করে concurrent race condition কমানো হয়েছে।
- Process crash-এর পর `reserved` entry uncertain হিসেবে block থাকে; স্বয়ংক্রিয় retry হয় না।
- Initial spend, retry spend, maximum attempts ও প্রতি shot-এ সর্বোচ্চ একটি retry enforce করা হয়।
- Provider-side automatic retry বন্ধের জন্য `X-Fal-No-Retry: 1` request header ব্যবহারের contract রাখা হয়েছে। Live provider behavior এখনও পরীক্ষা করা হয়নি।

### C. Professional per-shot cinematography — `CF-CINEMA-1.0`

নতুন `runtime/cinematic_direction.py`, schema extension, orchestrator validation এবং task compiler integration যোগ হয়েছে। Opt-in standard চালু করলে প্রতিটি shot-এ অন্তত নিচের বিষয়গুলো structuredভাবে দিতে হয়:

- Emotion, intensity, audience effect এবং emotion অনুযায়ী camera movement-এর কারণ।
- Camera movement-এর ধরন, start/end framing state, timing, speed ও easing। Static camera-তে start/end state এক; moving camera-তে state আলাদা।
- Composition, focal length এবং lens intent।
- Focus target, locked/tracking/rack-pull/deep-focus আচরণ, focus rationale ও rack-focus transition target।
- Motivated light source, direction, quality, fill/rim strategy এবং colour temperature।
- Colour look, white balance, exposure, highlight roll-off ও shadow detail।
- Skin-tone reference/protection, natural texture, no-waxy-skin ও no-beauty-filter constraints।
- Screen direction, eyeline axis, continuity ও photorealism notes।

Task compiler এই নির্দেশনাগুলো image/video handoff brief-এ পাঠায় এবং Major QC acceptance criteria তৈরি করে। এটি provider-neutral creative contract: কোনো AI model বা provider বাস্তবে dolly, rack-focus বা নির্দিষ্ট colour control প্রয়োগ করে—এমন নিশ্চয়তা নয়। Legacy analysis আগের মতো validate করে; নতুন professional production-এ `cinematography_standard: CF-CINEMA-1.0` opt-in করতে হবে।

### D. ছয়-লাইন narration regression

`tests/test_p1006_audio.py`-তে ছয়টি আলাদা synthetic dialogue clip actual `mix_audio()` path দিয়ে music sidechain, room tone ও SFX-এর সঙ্গে mix করা হয়। Final output-এর প্রতিটি narration window RMS দিয়ে যাচাই, পূর্ণ duration, clipping ও audio QC পরীক্ষা করা হয়। ছয়টি পৃথক clip-ই audible হওয়ার test pass করেছে।

এটি synthetic local test audio; Nadia-র পূর্বের delivered MP4 বাস্তব narration দিয়ে পুনরায় render বা editorial review করা হয়নি। তাই পুরোনো delivered MP4-র defect বাস্তবে ঠিক হয়েছে—এ দাবি করা হচ্ছে না।

### E. Retention ও privacy clarification

Retention assessment-এ request-history payload, application logging, request data URI, generated fal CDN media, GCS output এবং ZDR-কে পৃথক বিষয় হিসেবে লেখা হয়েছে। `X-Fal-Store-IO: 0` একাই ZDR বা application-log retention বন্ধ করে না। Character Elements data URI payload-এর exact endpoint acceptance এখনো UNCONFIRMED; schema/documentation দিয়ে নিশ্চিত না হলে Gate B বন্ধই থাকবে।

Selected endpoint-এর GCS output public-by-link হতে পারে; GCS ACL/expiry/retention নিশ্চিত নয়। CDN lifecycle guarantee GCS output-এ প্রযোজ্য বলে দাবি করা হয়নি। এই data-exposure blocker-এর জন্য Gate B এখনও BLOCKED।

## 3. পুনরায় চালানো targeted tests

| Suite | Check | Result |
|---|---:|---|
| R2 image-to-video | 90 | PASS |
| R1 auth/retry + concurrent reservation | 79 | PASS |
| R1 media/profile/duration | 49 | PASS |
| R1 Elements payload | 34 | PASS |
| R2 preflight | 100 | PASS |
| Storyboard coverage | 75 | PASS |
| Production analysis schema/runtime | 220 | PASS |
| Cinematic direction | 18 | PASS |
| Audio six-clip regression | 59 | PASS |
| Task compiler | 118 | PASS |
| Production orchestrator | 178 | PASS |
| P1-006 project | 73 | PASS |
| P1-006 assets | 89 | PASS |
| P1-006 voice | 38 | PASS |
| P1-006 timeline | 45 | PASS |
| P1-006 delivery/QC | 64 | PASS |
| P1-006 end-to-end offline render | 16 | PASS |
| Provider contracts | 165 | PASS |
| Media adapters | 51 | PASS |
| Provider URL security | 170 | PASS |
| **মোট** | **1,731** | **সব PASS** |

অতিরিক্ত যাচাই:
- `tests/test_schemas.py`: PASS (legacy schema compatibility-সহ)।
- `scripts/validate-repo.py`: PASS।
- `scripts/generate-registries.py --check`: PASS।
- `scripts/generate-routing-catalog.py --check`: PASS।
- সংশোধিত runtime/test modules-এর `py_compile`: PASS।

## 4. Timeout / অসম্পূর্ণ verification

- `tests/test_p1006_assembly.py`: local container run timeout; PASS নয়।
- `tests/test_p1006_r1_character.py`: local container run timeout; PASS নয়।
- Extracted ZIP-এ `.git` directory ছিল না; তাই complete `tests/run-tests.sh`-এর git-dependent checks local clone হিসেবে চালানো হয়নি। CI-তে পূর্ণ workflow চালানো আবশ্যক।
- End-to-end offline render 16/16 PASS হলেও এটি mock/local pipeline; external I2V provider-এর real output নয়।

## 5. নিরাপত্তা ও উৎপাদন সীমা

- কোনো paid provider/API call করা হয়নি।
- কোনো production credential ব্যবহার করা হয়নি।
- কোনো real character reference image বা keyframe generate করা হয়নি।
- কোনো real I2V clip বা final video generate করা হয়নি।
- Audio proof synthetic local tone fixture-ভিত্তিক।
- Authorization record fingerprint signature নয়; trusted approval-record distribution/lifecycle এখনো product integration-এর কাজ।
- Character Elements data URI compatibility with selected endpoint unconfirmed।
- GCS output ACL/retention/public-link exposure unresolved।
- Real cinematography, camera/focus motion, skin tone, grade, face consistency, physical realism ও final edit quality provider output ছাড়া প্রমাণিত নয়।

## 6. সিদ্ধান্ত

R2 code correction বাস্তবায়ন ও targeted regression verification সম্পন্ন। তবে local assembly ও character tests timeout করেছে; সুতরাং full branch CI-তে সেগুলোসহ সব job pass না হওয়া পর্যন্ত engineering verification-ও সম্পূর্ণ বলা যাবে না।

**Gate A: NOT APPROVED. Gate B: BLOCKED.** Public-by-link GCS exposure এবং endpoint Elements input contract নিষ্পত্তি না হওয়া পর্যন্ত কোনো paid generation নয়। PR #5 Open/Draft/Unmerged থাকবে।

## 7. Post-commit CI finding এবং manifest regeneration

Commit `dbc379dd6380fc2f7485747833254165ae13b11a` push করার পর CI run #284 শুরু হয়। এর ফল:

- `p1-006-execution`: PASS — project/assets/voice/audio/timeline/assembly/QC/delivery/E2E ও R2 I2V suites অন্তর্ভুক্ত।
- `windows-compat (3.10)`: PASS.
- `windows-compat (3.12)`: PASS.
- `p0-validate`: FAIL — report/manifest validation-এর ৬টি check group ব্যর্থ হিসেবে চিহ্নিত হয়। মূল failure ছিল R1 release manifest: ১৪টি বিদ্যমান ফাইলের hash/byte count R2 content-এর সঙ্গে আপডেট হয়নি এবং R2-এর পাঁচটি নতুন file manifest-এ ছিল না। একই `test_reports.py` command non-zero হওয়ায় ওই command-ভিত্তিক report groups-গুলোও failed দেখায়; অন্য P0 schema, routing, installer, authorization, security, P1-004, P1-005 ও P1-006 execution checks pass হয়েছিল।

এটি runtime test failure নয়; এটি বাস্তব release-integrity failure, তাই উপেক্ষা করা হয়নি। R2 provenance-সহ manifest এখন ৩২১টি managed file-এর জন্য পুনরায় তৈরি হয়েছে। প্রতিটি listed file-এর SHA-256 ও byte size স্থানীয়ভাবে independently verify করা হয়েছে; CHECKSUMS.txt-ও নতুন manifest/build-report/BUILD_REPORT_P0 hashes দিয়ে আপডেট। `tests/test_reports.py`-এর manifest count ও provenance assertions একই generation-time head model অনুযায়ী সংশোধিত হয়েছে। Local `test_reports.py`-তে manifest, provenance structure, report/checksum এবং path-security assertions PASS; শুধু `base_commit exists locally` check extracted snapshot-এ `.git` না থাকায় চালানো যায়নি—CI clone-এ এই check পুনরায় হবে।

নতুন metadata commit-এর পর CI run #285-এ পূর্ণ P0 validation পুনরায় যাচাই করতে হবে। Run #284-কে overall PASS বলা হচ্ছে না।
