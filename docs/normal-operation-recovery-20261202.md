# 2026-12-02 integrated operational recovery

Scope: transport/persistence only. Daily authority, retained source archives,
all saved LOCK/BET/NIGHT bytes and all prediction/model/KPI rules stay immutable.

## Implemented and locally verified

- Full-state and delivery-cache promotion now require the retained same-day
  authority and exact existing LOCK bindings. An incomplete job can still retain
  valid authority and predictions. Completed MORNING before the first LIVE needs
  no fabricated PREDEADLINE binding. Unverified full ciphertext goes to a distinct
  `g11-failure-evidence-v1-*` cache namespace excluded from existing restore lanes.
- Normal NIGHT enters the already-activated read-only exhibition input decoder
  scope, matching the existing saved-publication path. No new activation or
  acquisition, no change to the day's source pin.
- Eligibility: 13 offline tests including 3 using the existing private authority
  implementation in a disposable archive; source not copied into this repository.
- Normal NIGHT entrypoint: 3 focused offline tests. Existing full checkpoint
  persistence gates: 9 tests. Fixture results are not production results.

## Confirmed current evidence

- No new Actions after run 46683828290 (2026-12-02 00:49:58 JST) in the
  queried run index. Its WILD4 job waited for the current canonical state.
- Normal and watchdog cron expressions exist. Account billing and individual
  workflow activation remain unverified; repository is public and enabled.
- Accepted 2026-11-28 MORNING feed matches protected authority
  `819fd40eb3a5000707af4061529a7686260cfdc6dfe889cba33e56ffa272b9d4`.
- G11 Site readback with Python's default client received 403/error1010, while
  the existing curl readback returned the protected November 28 record and a
  date-specific 404 for December 2. Cloudflare documents descriptive application
  User-Agent as its supported client configuration. User explicitly approved this exact self-Site-only configuration after automatic
  review held the first probe. The corrected read_accepted_day returned the protected November28 authority
  and legitimate absent-day results for November29/30 and December1/2; implementation keeps exact-origin, hash,
  no-redirect and accepted-morning guards unchanged.

## Remaining, not declared recovered

- Actions schedule creation, real runner execution of this revision, same-day
  authority restore from an authentic original, new shared input acquisition,
  each of three engines' timely formal LOCK/publication/readback and NIGHT.
- Existing failed caches are preserved. No blind fallback or cache deletion.
- PR boat-brain-lab#216 is still draft at bbed934aa7cbb778fe5a5dcc4c355dac48aacfad.
  Reuse its alternate-receipt binding after actual saved-state validation; do
  not merge merely because its isolated tests passed.
- The Site adds an incident-backed black/excluded-day projection. Verified
  accepted canonical feeds override incident absence rules. Missing HTTP data
  alone is not proof that a saved original never existed. No synthetic feed or
  retrospective prediction is created.

Status: PARTIAL; implementation and local verification are distinct from real
acquisition, timely saved LOCKs, public display and settled NIGHT evidence.

## Applied evidence and next gate

- Relay main commit: https://github.com/tatsuuut/-g11-official-data-relay/commit/79bb16540ca7e67d4685459d4f96b4272e94eadb
- New runtime startup: https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46838942007
- Contract gate: https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46838941995
- Site version547/source93a6afea1856020c9a0ec88bf85cf8618dbf7e99 published.
  Production browser verified 2026-12-02 BLACK and no normal daily panels.
  /api/g11-day-validity verifies Dec2 excluded; Nov28 confirmed canonical.
- Supported client identification reference (read 2026-12-02):
  https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/
- Watchdog now honors exact-day explicit incident exclusion from the own-Site
  status API before spending same-day-rescue attempts. Its 3 new tests plus
  existing 60 watchdog tests passed; actual Dec2 status GET returned true.
  Unknown/unavailable status does not pretend that a canonical record is absent.
- Schedule creation still requires a scheduled-event run, separately from the
  confirmed push-event startup. No today's post-deadline forecasts were generated.

## Actual post-application outcomes

- runtime46838942007: DRY_RUN_PASS; STATE_PRESENT=false for Dec2.
  Dec3 NEXT_OPERATIONAL_DAY_AUTHORITY_DRY_RUN passed with original approved
  source614905a4, prediction_executed=false, production_state_mutated=false,
  site_write=false. Contract gate46838941995 passed both jobs.
- Watchdog commit: https://github.com/tatsuuut/-g11-official-data-relay/commit/f1cc3bc7a1e45e8df77380d98d0515d7f994abda
  Actual run: https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46839599762
  Log: G11_DAYTIME_RECOVERY=EXCLUDED_DAY_NO_AUTHORITY_NO_REGENERATION.
  No rescue dispatch or official acquisition was made by that run.
- Existing original-recovery run46087167919/job140799335634 already reports
  ORIGINAL_CHECKPOINT_NOT_RETAINED for Nov27. The unchanged original cache
  selection was not rerun. This blocks original-state validation of PR216;
  fixture evidence cannot substitute for lost receipts/LOCKs or NIGHT facts.
- Missing normal NIGHT on excluded Nov29-Dec2 cannot produce valid new P3
  training samples. Existing facts and learned model files remain untouched.
- At the latest bounded query, no new schedule-event run was confirmed.
  Push-event startup and watchdog behavior are verified separately. Account
  settings inspection is held at GitHub's existing 2FA verification reminder.
  User approval for postponing this one reminder was requested after automatic
  review rejected the initial click; no 2FA/account security setting was changed.

## Changed files

Relay (this repository):
- .github/workflows/g11-free-runner.yml
- scripts/audit_public_surface.py
- scripts/daily_runtime_bootstrap_v1.py
- scripts/checkpoint_authority_eligibility_v1.py
- scripts/test_checkpoint_authority_eligibility_v1.py
- scripts/rescue_night_result_parser_v1.py
- scripts/test_normal_night_saved_input_scope_v1.py
- scripts/test_runtime_preparation_v1.py
- scripts/predeadline_watchdog_v1.py
- scripts/test_watchdog_excluded_day_v1.py
- docs/normal-operation-recovery-20261202.md

Site source93a6afea1856020c9a0ec88bf85cf8618dbf7e99:
- app/page.tsx
- app/globals.css
- components/g11-day-validity.tsx
- lib/g11-day-validity.ts
- worker/g11-day-validity.ts
- worker/index.ts
- tests/g11-day-validity.test.mjs
- tests/g11-day-validity-server.test.mjs
- lib/g11-app-release.ts (generated release identity)

boat-brain-lab source/model/logic files: no changes; PR216 inspected and held.

## Route and engine verification limit

Route1 national STOP policy unchanged. Route2 registered published input/venue
odds adapter and route3 BOATCAST/original exhibition decoder remain connected
through the existing shared capture path; same source restrictions, provider
holds, deadline checks and approved hashes remain. No new real acquisition via
any of these routes was asserted. The saved decoder's normal-NIGHT wiring was
repaired; alternate archive receipt validation remains PR216's unfulfilled gate.

P3, Goripan and Abeken: no new formal Dec2 outputs, no retrospective LOCK
promotion, no new training counts. Inference coefficients, bet generation,
confidence, turbulence, scoring KPIs, model bytes and frozen source pins unchanged.

## Scheduled-trigger registration refresh

Public unauthenticated GitHub GET /actions/workflows confirms both normal and
watchdog workflow states are active. Private UI/2FA deferral is no longer needed.
The previous scheduled actor is tatsuuut; account suspension is NOT established.
As an authorized bounded recovery attempt, replace only equivalent minute syntax
*/5 with 0-55/5 on each workflow's daytime expression and retain both spellings
in the normal phase resolver for queued older events. UTC/JST fire times,
frequency, morning02:15/watchdog02:17, all limits and concurrency are unchanged.
This refreshes the cron registration per GitHub's documented troubleshooting
route; an actual new schedule-event run is still required to confirm recovery.
Source: https://docs.github.com/en/actions/how-tos/troubleshoot-workflows
Skip only redundant push CI for this schedule-equivalent update after the real
resolver tests and public-surface audit pass. Already completed gate46839599661
and actual watchdog46839599762 are retained as separate implementation evidence.

The runtime now has a stdlib-only operational-day-scope preflight before the
private-state job. A verified excluded day skips heavy restore and forecast
execution with successful exclusion status, preventing repeated authority
failures/cache writes on a deliberately black day. Native MORNING, validation
pushes, dry-run, unknown days and valid saved historical NIGHT retain their
existing gates. Twelve new preflight tests and sixteen actual shell resolver
checks passed; the live Dec2 preflight returned skip=true. Additional changed
files: scripts/excluded_operational_day_v1.py,
scripts/test_excluded_operational_day_v1.py,
scripts/test_scheduled_phase_routing.py, and the watchdog workflow cron syntax.

## Final bounded verification snapshot — 2026-12-02 17:31 JST

Latest applied operational commit:
https://github.com/tatsuuut/-g11-official-data-relay/commit/0efac7de7d39b58fd8b587186c05a5bf784ceb8c
The workspace and pushed source matched before this report-only update.
Site version547 is published and Dec2 black display verified in production.
All four incident dates (Nov29/30 and Dec1/2) returned NO_CANONICAL_MORNING,
normal_operation_eligible=false,
canonical_records_mutated=false; Nov28 returned canonical confirmed.
Both actual source contract gates46838941995 and46839599661 passed. Runtime
safe validation46838942007 and watchdog46839599762 succeeded in their stated scopes.
The preflight's live Dec2 decision was skip=true before private restoration.
Four bounded public schedule-index observations through08:31:28UTC still found
zero schedule-event runs after08:25UTC. Cron registration refresh is applied,
but periodic firing is NOT verified or declared recovered. Account billing/
schedule-actor restrictions are not established by the available evidence.

Overall PARTIAL. No new official input, three-engine timely formal LOCK or
settled NIGHT/learning is claimed. Those require a genuine canonical morning
and actual subsequent race/day evidence. Do not regenerate excluded dates.
Resume from this snapshot rather than repeating prior logs or isolated tests.

## Independent start for normal operation from December 3 JST

The daily 02:17 JST backup checks the date-specific production feed and existing
runs. When normal operation is missing, it sends one dated request through
`ops/morning-wake.txt` on main. The public workflow checks the exact request
and current clock, shares the native watchdog's concurrency group and twice
checks feed absence and run status before requesting the existing MORNING on
main. Its manual dispatch uses the normal authority, LOCK and publication gates.
During setup, Dec3 had no accepted feed and no confirmed day exclusion.

- [Implementation](https://github.com/tatsuuut/-g11-official-data-relay/commit/194d2fb5938e954f65a0a1d3d0d7ffe9f6a4747d) and [production marker test](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46844416843/job/143332912035). At 17:46 JST the actual job recorded `OUTSIDE_MORNING_WINDOW` before any MORNING dispatch.
- The initial contract run detected two obsolete cron literals in the public contract checker. [The fix](https://github.com/tatsuuut/-g11-official-data-relay/commit/1893c1421b1418d0baac264a372338966bd6be3e) checks the registered five-minute schedule and both routes for queued events. The related local suites passed 52 tests. Both production jobs passed (public runtime preparation and the full contract). [Production contract run](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46844622097).
- At 17:48 JST the public Actions index still had zero new schedule events since 17:40 JST. The confirmed backup commissioning result is limited to the marker and out-of-window stop.
- The first-day checks are scheduled for Dec3 08:00 and 22:00 JST. Verify the first real three-engine predeadline LOCKs and publication, then settled NIGHT, P3 learning and app readback against the same saved authority.

## December 2 follow-up, 18:25 JST

- The authorised production readback for Goripan returned HTTP 200 for Nov27. The day authority and response SHA matched. The saved projection contained 70 formal rows. Wakamatsu 12R was fixed at 20:29:45.985570 JST against a 20:30:00 deadline. This establishes a historical saved record. Its delivery time and the two other engines' ordered tickets were not established by that projection. The December 3 verification now uses this readback when needed. [Production readback](https://g11-race-lab.higatatsunori2.chatgpt.site/api/g11-feed?view=wild4-readback&date=2026-11-27)
- The two pending native archive-admission tests in private PR216 initially failed during fixture preparation because the morning workbook projection was missing. The fixture now builds the projection using the existing production projector. All seven tests in the module then passed offline, including saved BOATCAST venue odds without national odds and saved exhibition with national odds. The commit changes only the test. The PR is still a draft. [Test change](https://github.com/tatsuuut/boat-brain-lab/commit/5d31f1ea001555cf3797940037c364316baf658f) · [PR216](https://github.com/tatsuuut/boat-brain-lab/pull/216)
- The earlier Nov28 inventory found no matched Nov27 predeadline files. The Dec1 final descendant cache was independently restored once into a disposable runner directory, authenticated, and inspected read-only with networking disabled. Cache ID 11388908304 held the correct Nov27 authority, source archive and all 88 model bindings. Of 719 MORNING file bindings, 30 matched and 689 were missing. All 605 PREDEADLINE file bindings across 70 binding records were missing. The Wakamatsu 12R saved prediction, venue-market and published-exhibition files were absent, and the official result receipt and bytes could not be matched. No predictions, production state, or Site data were written. The audit job completed with inventory result `NOT_RECOVERED`. PR216's replay of the actual Nov27 failure remains blocked. [Earlier inventory](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46085709561/job/140794656223) · [Scoped reader](https://github.com/tatsuuut/-g11-official-data-relay/commit/5303ff7b71df6776ad77fa85cc4867aeb58de8aa) · [Production inventory](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46850409509/job/143353357357)
- The public Actions index still showed no new scheduled run in the latest interval through 18:25 JST. The daily 02:17 backup and the December 3 08:00 and 22:00 JST verification tasks are enabled. Timely three-engine December 3 tickets and NIGHT learning still require real same-day evidence.
- A fresh MORNING checks the target date's accepted feed and saved authority. The missing Nov27 predeadline files do not block this path for Dec3. The previously completed Dec3 dry run verified disposable authority creation and restoration with the approved source and saved models. [Dec3 dry run](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46838942007)

## December 3 shared predeadline inputs and result traffic

For each race, the normal successful nationwide capture fetches one beforeinfo response and one odds3t response. P3, WILD4 and Abeken consume the saved inputs. Subsequent jobs reuse verified inputs from the checkpoint. Keep existing safety limits for incomplete responses, provider refusals and approved fallback sources. The first Karatsu race on December 3 produced two successful nationwide acquisition calls. [Live job](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/46993612373/job/143868067547) · [Reuse regression tests](../scripts/test_predeadline_content_retry_v1.py)

Count intraday result traffic separately. The Site checks a shared official daily payout list and stores confirmed race-specific results in its result cache. An already confirmed result can serve all three engines. This morning's cache contains verified results for Karatsu 1R and Ashiya 1R. A cache row establishes a saved result, not the number of upstream list checks. [Result view](https://g11-race-lab.higatatsunori2.chatgpt.site/api/g11-feed?date=2026-12-03&view=v53-final)

## December 3 repair applied — 23:54 JST

This entry supersedes the earlier "private source files: no changes" statement
only for the explicitly identified collector repair. Historical incident evidence
above is retained. Existing LOCK/BET/NIGHT bytes and the December 3 authority and
frozen runtime remain unchanged.

### Applied runtime and evidence changes

- Public PR267 merged at
  [9291af92811d5686192800253c481cc082856846](https://github.com/tatsuuut/-g11-official-data-relay/commit/9291af92811d5686192800253c481cc082856846).
  The inline M1 NIGHT reader had pushed the public workflow to 140492 bytes,
  exceeding the unchanged 139103-byte surface limit and blocking runtime and
  watchdog startup. The reader is now a bounded, read-only helper; the workflow
  is 139086 bytes. Native model and validation seals, scope, date and support
  are checked. Output includes model availability/SHA and recorded reasons;
  old artifacts without per-scope attribution explicitly remain unrecorded.
  The step is optional and restricted to successful frozen normal NIGHT.
- Exact-source gate
  [47129678495](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47129678495)
  passed, including eleven native M1 reader cases and the frozen-LIVE exclusion
  regression. Merged-main gate
  [47130504308](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47130504308)
  passed. Merged-main runtime
  [47130503916](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47130503916)
  passed the public-surface guard and dry-run. Its fixture receipts and next-day
  authority dry-run are not real production acquisition or publication evidence.
- Public PR268 merged at
  [dee0251eb500949008631c2dff2871e7c3419e13](https://github.com/tatsuuut/-g11-official-data-relay/commit/dee0251eb500949008631c2dff2871e7c3419e13).
  After the existing verified PREDEADLINE GET and immutable delivery receipt,
  P3 and V53 independently record each formal snapshot's first retained verified
  server observation under
  `daily-runtime/{day}/delivery-first-readback/{P3|V53}/{race}-{snapshot}.json`.
  Existing evidence and its original receipt are verified and retained on retries.
  The helper adds no network request and failures cannot reverse successful
  canonical delivery. Existing full/compact persistence includes these sidecars.
- PR268 gate
  [47130648887](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47130648887)
  passed both required jobs. The delivery suite passed 67 tests, including ten
  new behavioral cases. Tested merge16b3408044058673c5d6bb6fdd7fa8c65c90c125
  and reviewed head3040466ec362848cb7aa2a5f2d5af8deedd595f3 share exact tree
  f2b25f59958994d2a56db070d5f7f86a315edcfe.
  Independent review found no actionable blocker.
- Timing evidence is explicitly an upper bound on publication, not device arrival.
  A first recorded GET after the deadline does not prove late publication.
  P3's unavailable public LOCK-save time stays null; capture time is not substituted.
  Goripan timing and the user's actual presentation time are separate evidence.
  The existing saved-LOCK-before-pause ordering is retained, but full production
  latency improvement and a timely subsequent LIVE remain unproved.

### M1 collector repair and next-MORNING activation

- Private [PR219](https://github.com/tatsuuut/boat-brain-lab/pull/219) merged at
  d82ac5fc8aa785fdc68465f8264948113dc52c5a. Verified attributable rejections block
  their own scope; unassignable source failures and duplicate races remain global.
  Rejected records are never admitted. A scope whose verified rows are all rejected
  gets a sealed n=0, unfitted review bundle; its old fitted version stays in history.
  Sealed model summaries now retain per-scope/global issues, model SHA/availability,
  training hits/misses/days, actual last development date and fit shortfalls.
  Fit, issue, load_bundle, thresholds, generation math and certification rules
  are unchanged.
- Current-head audits
  [47130191474](https://github.com/tatsuuut/boat-brain-lab/actions/runs/47130191474),
  [47130191337](https://github.com/tatsuuut/boat-brain-lab/actions/runs/47130191337)
  and [47130191311](https://github.com/tatsuuut/boat-brain-lab/actions/runs/47130191311)
  all passed. The critical audit passed 148 confidence/evidence tests including
  seven new source-isolation cases. Next-morning validation passed three quarantine
  cases and 78 permanent authority/accounting/runtime cases.
- Next-day promotion used the constitution's approved API alternative. The named
  promotion workflow was NOT dispatched. All eight existing promotion module
  suites passed across jobs144337462243 and144337462181 in run47130191474.
  Both checked out merge087ca12f10a346af412382d94d6aabb4f0cee68e, whose full tree
  0c6c260e5f9b547d353ad6ff8a9ec12bac44c4c6 matches reviewed headbe4164aa and the
  actual main merge d82ac5fc. At update time, candidate equaled main; the approved
  source84065196ea9465209a7524af130d290a045841a5 was its ancestor
  (ahead23, behind0). A force=false update with that expected prior SHA advanced
  `g11-daily-runtime-approved` to d82ac5fc8aa785fdc68465f8264948113dc52c5a.
  Ref readback confirmed the exact SHA. No branch rule or current-day authority
  was altered. The next actual MORNING still must confirm its adopted source.
- This does not retrospectively reprocess December 3 models or issue confidence
  for insufficient scopes. The fit minimum remains n>=30 with at least five hits
  and five misses. A thirteen-ticket scope with n=10 remains insufficient.
  SOURCE_REVIEW_REQUIRED blocks grade certification, not automatically a fitted
  SHADOW estimate. MODEL presence and support must be checked separately.
  TRAINED_THROUGH is the collection cutoff, not the last actual development sample.
  The fixed October29–December17 validation window and further grade gates remain.

### Independently verified December 3 operational NIGHT

The actual pre-repair NIGHT
[47120950274/job144304608401](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47120950274/job/144304608401)
recorded the completion receipt at 23:08:32 JST: formal races142, results142,
pending0; authority, finance, immutable NIGHT checkpoint, atomic transaction and
SITE_GET_READBACK all PASS; MORNING/PREDEADLINE LOCK mutations0 and prediction
recalculation0. The 144-race schedule separately excludes 20261203-20-03 and
20261203-20-08 for five-entry B-card cardinality. Do not describe all144 as admitted.

- December3 authority: 3ba01ebeb0bb73cd6a627d04b4165f83eb87660427571b20296ca41c6d945dc1
- Frozen runtime: 614905a4001d6f4392ece21f49a30b3b4991581c
- Receipt SHA: a6b5dab604d8b58a65423a6c63d1262cfe6704aac49e9cfe942d8ebaad542b63
- Site payload/GET SHA: 253f100f58c02b184763834c49d43e94e08317bb898941fa27d2b3d4ff303829

The same real NIGHT collector reported M1 candidates2881, eligible2684,
unsettled/refunded38 and rejected159, with114 model scopes all marked
SOURCE_REVIEW_REQUIRED by the old aggregate issue logic. The general research
collector's source_issues0 is a different scope. Neither these logs nor fixture
success prove that all114 scopes had fitted models. New collector processing,
actual model SHA/support and actual subsequent saved LIVE remain separate gates.

### Existing December 4 verification handoff

The already enabled December4 08:00 JST confidence/LIVE check retains its original
schedule and its instruction to present verified saved tickets before investigating
confidence. Its prompt now carries the applied refs, promotion proof, real NIGHT
receipt, preserved support/certification rules, and timing-evidence limits.
No extra official acquisition, private diagnostic run, historical regeneration or
new schedule was requested for this closeout.

Status: code repairs applied and tested; next-MORNING source approved and read back;
December3 formal NIGHT completion verified. New-source actual M1 processing,
subsequent formal LIVE, timely publication and user presentation require their
own natural-run observations. Do not call those future gates already recovered.

## December 5 missing MORNING — verified startup and handoff defect

The observed Dec5 scheduled runtime
[47420833509](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47420833509)
started at 05:39:39 JST. Its scope step returned `BEFORE_MORNING_START` at
05:39:45; the private runtime was skipped although the overall run succeeded.
The success-event watchdog then attempted a nonexistent current-day feed and
failed with `DAY_FEED_NOT_YET_PUBLISHED` in
[47420869870](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47420869870).
The queried Actions index through 08:36 JST contains no normal MORNING or
scheduled morning-watchdog execution after 06:20. This does not establish why
GitHub failed to create those schedule events.

The 06:20 start floor was introduced in
[f86a3d4](https://github.com/tatsuuut/-g11-official-data-relay/commit/f86a3d487d2b632b1c50bdf660456db3a22aa62d)
on Dec3, effective Dec4. It exposed the preexisting handoff assumption that a
successful workflow meant a completed MORNING. Dec4 LIVE/input repairs in
PR270–273 did not change that floor or the morning cron expressions.

The independent 06:22 JST task was found paused and has been re-enabled with
its existing prompt and schedule. Next due: Dec6 06:22 JST. Its last configuration
update was Dec4 08:50:29 JST; that timestamp alone does not establish who paused
it or when that specific setting changed. No late wake marker was written.

The handoff fix verifies the exact upstream run attempt's actual private-runtime
and app-readback steps before consulting the saved MORNING. Scope-only success
does not arm or dispatch. Existing saved-feed, authority, deadline and active-run
checks remain. A separate prior bootstrap dispatch is not required. Explicit
feed404 returns `MORNING_NOT_PUBLISHED`;403,500 and timeouts remain errors.

Production still showed the accepted Dec4 NIGHT. The seven retained Actions
caches contained no Dec5 runtime state. The Dec5 morning's authority/LOCKs were
not recovered. After08:00 the existing delayed lane requires a retained same-day
authority; a simple rerun cannot establish an absent original. No formal daily
authority, prediction, model, LOCK, research count or timestamp was fabricated.

Status: startup backup restored; handoff correction prepared and regression
tested. These changes do not establish today's publication, new official inputs,
three-engine timely LOCKs or NIGHT. Deployment evidence follows separately.

### December5 applied handoff correction

- [PR275](https://github.com/tatsuuut/-g11-official-data-relay/pull/275)
  merged as2b64f026b53d0ddff31fad89ccddc07e98e34542. Main readback has the exact
  reviewed treea1b035517fe77457049d887f567268fe73ef762b and only the two watchdog
  files plus this existing ledger differ from the previous base.
- [Contract run47448360165](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47448360165)
  passed public-runtime-preparation and contract at reviewed headb88c84f6.
  Local evidence:14 focused morning-arm tests,76 full watchdog tests, public
  surface audit and diff check passed. A real successful Dec4 MORNING job also
  exposes the exact run/attempt and successful step metadata used by the fix.
- The existing validation-only push marker prevents a known ineligible late
  rescue dispatch on this merge. Contract CI and all schedules remain enabled.
  The06:22 backup was read back active, nextDec6 06:22 JST.
- Latest production database readback still contains Dec4 NIGHT; no Dec5
  publication was restored or claimed. A previous-NIGHT-parent rescue would
  require a new nonformal producer contract, authenticated retained-parent
  verification and complete initial/LIVE/NIGHT/checkpoint integration. The local
  prototype is not deployed. Its existing prediction lane supports P3/Abeken,
  not normal WILD4. Do not replace today's absent formal authority with it.

### December 5 verified previous NIGHT and bounded nonformal rescue

The read-only parent audit in [PR276](https://github.com/tatsuuut/-g11-official-data-relay/pull/276)
was merged as a4b3ce46d5b9951aa0160eda11ecdbea9fc11a69. Actual audit
[47451718766](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47451718766)
passed at 09:06:59 JST. It restored only cache ID11584163501, exact key
`g11-state-v4-published-2026-12-04-47370807237`, metadata size4089752816,
then rechecked that identity, authenticated the complete GPG archive and
extracted an unreset disposable state. The original retained verifier ran
offline with read-only state and no credentials. Cleanup also passed.

- Retained source: d82ac5fc8aa785fdc68465f8264948113dc52c5a.
- Parent authority: 37e5fee280077a62a78c11f33b375d35feed95e5b70ea4f8f16efabe85bd1da0.
- NIGHT checkpoint: 2ebd03425d86a501482a4955c4160eb042fd860d6bf468ee8d25bfaa9d9007de.
- NIGHT canonical feed: afa4dd22dd6aa969ef5ac595be2afe718d9ce178d435dd4e3826fe1c6ce779ac.
- Completion receipt: e21c31a7e2e823c8f093b46a4b0688a1dfaa3a942857e248358b0734ff00e1da.
- Verified653 MORNING bound files,773 PREDEADLINE bound files,88 model files
  and1987 required retained files. No prediction, production mutation or Site
  write occurred. This establishes the actual parent, not today's publication.

The separate proposed production integration admits an initial rescue only on
Dec5 with explicit manual `missing_morning_parent=true`, the exact approved
source and an actually missing current-day feed. It preserves the verified
Dec4 NIGHT before the ordinary day reset. It never creates Dec5 canonical
authority or MORNING LOCKs and never changes the formal08:00 cutoff.

The new typed boundary keeps original source/models, real creation timestamps,
the existing300-second deadline margin and zero formal/research eligibility.
Only existing P3/Abeken rescue inference is in scope. Normal WILD4, true_ai and
the three-engine morning contract are not established by this recovery.
Saved typed LIVE/NIGHT can continue without the initial opt-in; initial parent
preservation alone cannot start new inference without it. NIGHT remains
result-only with the existing02:00 rollover cutoff.

Initial publication requires verified full-state persistence and actual Site
readback. A separate post-delivery full checkpoint with exact-byte readback
retains its delivery receipt before the first existing LIVE dispatch. Ordinary
WILD/research sidecars are excluded for the verified typed mode. Dec5 WILD
prewarming retains the early exact-cache equality check but waits for the
authority route; other dates keep their existing early timing.

Before independent parent/model copies, capacity checks require actual copy
bytes plus512MiB and5% headroom. They do not guarantee the later encrypted
checkpoint's peak storage. There is no hardlink, retained-state pruning,
unverified parent fallback, clock override or result-based prediction.

Local exact-source fixture tests exercise preservation, reset, source restore,
initial boundary/CLI, delivery, restored LIVE/NIGHT and first handoff. Input
acquisition, prediction and Site/dispatch networks are explicit test doubles;
real parent/source/model/LOCK verification is not mocked. The exact retained
modules are separately checked out for required CI and are never copied into
this public repository. Actual new-day acquisition, timely saves, publication
and continuation remain deployment gates and are not claimed by this entry.

### December 5 first actual rescue: initializer failure, no publication

[PR277](https://github.com/tatsuuut/-g11-official-data-relay/pull/277) passed
[exact-head contract47452641206](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47452641206),
including55 retained-source lifecycle tests with no skips, and merged as
20bdaf8f5199d4a37d5fea8c4d7929d11896817d. Main's tree exactly matched the reviewed
0ae3e091e93da9f76e22021a986a91e5b3acb944. This CI did not catch the initializer
precondition below because its store initializer doubles created missing parents.

The explicit initial [run47453387694](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47453387694)
restored the exact verified Dec4 post-delivery cache, authenticated/extracted
71,791 members, preserved the previous NIGHT and restored source d82. At
09:21:28 JST, before boundary completion or input acquisition/prediction, the
new helper called the retained store initializer without first recreating
`.relay-state/rescue`. The original initializer requires an existing safe parent
and a nonexistent store; it correctly raised `STORE_ROOT_PRECONDITION`.

The subsequent `DAILY_AUTHORITY_UNKNOWN` is secondary: no rescue boundary was
completed. No feed was published, no Site readback or first-LIVE occurred. The
failed state was saved only as
`g11-failure-evidence-v1-2026-12-05-47453387694-1`; it was not promoted to a normal
restore key. Overall failure was propagated at09:22:48 JST. A step conclusion
of success under `continue-on-error` is not runtime success; the archived stack
and final failure are the evidence.

The correction only creates/verifies the isolated rescue parent after the
read-only admission, copy-capacity, Site-absence and actual-clock gates. The
private initializer and its guards remain unchanged. Regression must execute
the actual approved initializer, rather than a parent-creating test double.
The new regression fails against the merged helper at the same initializer
precondition and passes with this correction. The five affected local test
modules pass all 56 tests with no skips using the exact approved authority,
rescue and official-store modules. Public-surface and whitespace audits pass.
Only one corrected fresh initial retry is planned after this failure. The first
failure counter exists in the quarantined state, not the original Dec4 cache;
restoring that original cannot be described as preserving a cross-run counter.
Do not reset counters or infer authorization for repeated fresh-base attempts.

The same constitution's Article2 supplement
`G11_WORK_OPERATION_CONTINUITY_V1_20261205` was saved and reread on Dec5 at
09:20:51 JST (document version19, constitution name/versionV1.7 unchanged).
It protects uninterrupted scheduled/backup/publication/continuation operation,
requires before/after execution-control comparison and actual-operation proof,
and preserves safe autonomous repair within existing authority. Existing
constitution text is unchanged. After these changes the independent06:22 JST
task remains active with next occurrenceDec6; the morning wake and critical
watchdog workflows remain active. Constitution saving is not operational recovery.

### December 5 corrected rescue deployment

[PR278](https://github.com/tatsuuut/-g11-official-data-relay/pull/278) was reviewed
at head `03023d415d923243bc465aebe0cb787a0ec7ed28`.
[Required CI47455052799](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47455052799)
passed at 09:35:52 JST, including all 56 affected lifecycle tests with no skips
using the exact approved official initializer. The merged main commit is
`ea77d7ad351a9fb6571c18f0b2c379cab7701c21`; its tree was reread and exactly matches
the reviewed `64e1d738a60e22205ed778f1a0b709ba4841200b`.

The one corrected fresh initial [run47455755607](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47455755607)
uses that commit, phase `same-day-rescue`, operational date `2026-12-05`, and
the explicit missing-parent flag. Its runtime started at 09:38:00 JST; verified
parent restoration and retained-source selection completed before private
runtime started at 09:41:02 JST. The actual outcome is recorded below after
verification; deployment and startup do not establish publication.

The corrected run failed at 09:48:48 JST while building its first feed:
`delayed_morning_recovery_v1.run` called `relay.v1.build_feed`, whose ordinary
`public_app_feed._wild_pack_public_projection` rejected
`WILD_BET_RUNTIME_STATUS`. This is after actual input acquisition and after
the retained code required a nonempty saved current-P3 set; exact saved P3/V53
coverage and timing still require an authenticated inventory. The input audit
reported 166 healthy races and two held rows (`20261205-20-02` and
`20261205-20-09`, each `B_ENTRY_CARDINALITY` with five entries), with no rejected
results. Those are input counts, not saved or published prediction counts.

The typed boundary verified as
`dbc79312db0862726318f1ec57416bfa242305c70a3d46ee95adccb238945c71`, with
`morning_complete=false`, `canonical_morning_promoted=false` and
`operation_success_proven=false`. The complete encrypted failed-run state was
saved as `g11-state-v4-published-2026-12-05-47455755607` (cache ID 11606674199,
4,643,405,862 bytes), restored and byte-verified at 09:52:27 JST. The cache name
does not prove publication: OIDC delivery, Site readback and first LIVE were
all skipped. The overall run failed at 09:52:31 JST.

No third fresh initial attempt is authorized by this ledger. Any further
recovery must first inspect that exact saved full checkpoint read-only and
offline, keep the source, models, snapshots and original timestamps unchanged,
and reconstruct only a separately identified nonformal display from already
saved predictions. It must not run acquisition/inference again, invent the
missing original generation-evidence file, fabricate WILD history, or weaken
the ordinary WILD/formal-authority guards. Actual public delivery remains
unverified until a separately verified saved-only path completes it.

Static next-day review found no new formal-authority dependency on this
nonformal day: normal cross-day reset removes day-specific rescue state,
retains normal models/history, and Dec6 MORNING selects the approved normal
source and creates its own authority within the existing morning window.
The Dec4 missing-parent marker does not activate the Dec6 typed route.
This establishes code-path compatibility only; it does not prove tomorrow's
scheduling, branch/model readiness, acquisition or publication.

### December 5 saved-checkpoint audit and content-digest correction

[PR279](https://github.com/tatsuuut/-g11-official-data-relay/pull/279) merged as
`dc6a7d86c4707cb224f12fbf41c860967c6a64e8` after exact-head
[CI47461389919](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47461389919)
passed all 56 affected lifecycle and 26 saved-audit/projection tests without
skips. The native test includes imports under the same write/network/process
denial guard used by the actual checker.

Actual read-only [audit47461969457](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47461969457)
authenticated and extracted the exact failed full checkpoint without reset at
10:35:28 JST. It contained 631 MORNING snapshot files; the actual encrypted
file was 4,643,297,739 bytes with SHA256
`fe80bcfd71c094b16e6bea03ea6eda045ff5ea220797774237fbd579408ca811`.
The immutable extraction evidence SHA256 was
`883f58702c461021099cb6b40ffc2968fb8fae52029393daaf4c39c98519ec76`.

The checker then failed at 10:35:35 JST with `P3_SAVED_INPUT_CHAIN`, before
emitting a verified prediction inventory or projection. Independent exact
source review found an auditor serialization defect: the retained CURRENT P3
producer and native reader use `canonical_sha`, which hashes compact canonical
JSON followed by one LF. The auditor and its handwritten fixture omitted that
LF. The correction is limited to this content digest; boundary, parent,
receipt, input, model, source and original-time checks retain their existing
contracts. Regression must use the actual hash-verified retained canonical
function and reject the former LF-less digest.

This failure does not establish corrupt saved predictions, and authenticated
extraction alone does not establish eligible or published predictions. No
production data was changed by the audit. Saved-only delivery remains blocked
until the corrected actual audit passes; there is no new acquisition or
initial inference retry.

The native-digest correction in [PR280](https://github.com/tatsuuut/-g11-official-data-relay/pull/280)
merged as `94759f25aa4e4435c85711533070ad0ae76ecbb1` after 17 affected local
tests passed with real GPG and the exact native canonical function. Hosted
[CI47462823320](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47462823320)
also passed while the corrected read-only audit ran.

Corrected actual [audit47462972938](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47462972938)
verified the saved inventory at 10:45:22 JST: 156 CURRENT P3 and 156 V53
snapshots form 156 verified pairs, with no unpaired predictions. The original
P3 save times are 09:47:53-09:48:37 JST, and V53 lock times are
09:47:52-09:48:36 JST. Verification covered 1,166 retained source files, 88 model
files, 12 official receipts and 166 official races. There is no canonical
MORNING authority, baseline feed, generation evidence or delivery receipt.
The snapshot inventory SHA256 is
`8f7440d078528d700df29d740bf945ed81fb5b2bbd48a84043724f4719b351f9`.
At that audit clock, ten saved pairs were already expired and 144 had more
than the audit's five-minute margin. These are audit-time counts, not public
delivery counts.

The subsequent in-memory projection stopped at
`NIGHT_SG_OFFICIAL_B_QUARANTINE_BINDING`. Source review identified a reader
configuration mismatch: the initial producer used the already-approved
November13 adjacent-full-rate B decoder; the projector called the raw retained
parser. The correction must reproduce that existing decoder in a private
namespace while keeping the saved bytes, receipt/member checks and exact
quarantine/race-set comparisons. This incident's producer reported no prior-K
quarantine; a nonempty prior-K quarantine remains outside this narrowly scoped
saved projection. Publication remains unverified until the actual projection
and the separately gated delivery succeed.

### December 5 saved projection: native ABEKEN boundary lookup

The B-reader correction reached main `0f79f633`. Actual read-only
[audit47464715303](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47464715303)
authenticated the same full checkpoint at 11:01:44 JST. Inventory verification
passed again at 11:02:32 JST with the same 156 paired predictions and snapshot
inventory SHA256 `8f7440d078528d700df29d740bf945ed81fb5b2bbd48a84043724f4719b351f9`.
At that audit clock, 15 saved pairs were expired and 139 had more than the
five-minute audit margin. These remain inventory-time counts, not publication
counts. The in-memory projection then stopped at `DAILY_AUTHORITY_FILE_MISSING`;
no projection receipt, public feed or POST was produced.

The retained ABEKEN public reader imports `authority_for_store` inside its
function. Its normal rescue path calls the old delayed-boundary verifier,
which requires a same-day formal parent. The typed missing-morning boundary
had already been independently verified, but the standalone projector had
not supplied that boundary to this version lookup. The previous native
renderer fixture mocked the entire ABEKEN callback and therefore did not
exercise this missing-authority failure.

The correction uses the exact source-pinned native ABEKEN reader with a
private function import binding. Only the exact isolated store and December5
date receive the actual verified typed rescue certificate. The certificate
must still equal the saved boundary and retain its content hash. This creates
no formal authority file and preserves native snapshot-response verification,
V53 version and decision validation, formal-pin checks, and original lock times.
The ordinary authority loader and reader remain unchanged outside that call.

The stronger fixture uses actual source-bound saved B, baseline45 and V53
snapshots with the native store reader, and exercises native P3 application
and target reconciliation. Independent review of the remaining MORNING
renderer paths found no additional authority lookup or state-writing branch;
the PREDEADLINE write branch remains excluded by the explicit MORNING phase.
Saved-only delivery PR281 passed its required CI at head `3391c90f`, but remains
blocked until the corrected actual read-only projection audit passes. There
is no new acquisition or inference retry.
