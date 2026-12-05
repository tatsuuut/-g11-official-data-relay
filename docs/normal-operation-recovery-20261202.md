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

### December 5 verified saved projection and saved-only delivery admission

The typed ABEKEN reader correction in [PR283](https://github.com/tatsuuut/-g11-official-data-relay/pull/283)
merged as `3a69cd8252009fad19758b7f45327e014010b14b`.
Actual read-only [audit47466304973](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47466304973/job/145503866132)
verified the full saved inventory and in-memory projection at **11:18:18 JST**.
The same authenticated ciphertext, typed boundary and original snapshot
inventory recorded above passed without reset, source/model changes, official
HTTP requests, inference, production writes or Site writes.

All 156 saved CURRENT P3/V53 pairs verified; 20 were already expired at the
audit clock. The read-only projection contained 166 schedule rows and admitted
135 saved pairs with more than the audit's 300-second publication margin.
Its feed SHA256 was
`05cf199da9dfd41b77e6d23a37c8779526a05397f98dad0212a7ccc7e535ed26`, and its
separate projection receipt SHA256 was
`8bf49eb3c3bf638acc1cb7a18810a6457366cefed9cc89e361b0705129c29d50`.
The audit explicitly reported `publication_proven=false`; these are verified
saved/projection counts, not public delivery counts. The original generation
start times remain unrecorded; no generation evidence was backfilled.

Saved-only delivery [PR281](https://github.com/tatsuuut/-g11-official-data-relay/pull/281)
was reviewed at final head `a707b38e28f72b7b742906f36c9a54d20c59437c`.
[Required CI47466393666](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47466393666)
passed at **11:18:18 JST**. The exact-source step passed 56 missing-MORNING
lifecycle tests, 36 saved-audit/projection/native-reader tests and 15 delivery
tests, with no skips in these three affected suites. Public preparation and
the contract job both passed. The delivery tests use explicit HTTP doubles;
actual Site receipt and continuation evidence must be checked separately.

The reviewed delivery merged as
`15ae58a0fb603e5d311d3f6b4ccbc282d1eb938e`. The single saved-only
[run47466928634](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47466928634)
was created at **11:20:24 JST**, with event `workflow_dispatch`, attempt 1,
phase `same-day-rescue`, date `2026-12-05` and the explicit saved-only input.
It retains the audited ciphertext pin and selects saved rows with a reviewed
900-second reserve before full checkpoint persistence; the original boundary's
300-second margin and original LOCK times are unchanged. The existing
60-second check immediately before POST, actual received-before-deadline
verification, full postdelivery readback and first-LIVE gates remain required.
At **11:22:15 JST**, the run was in progress; publication, actual admitted
counts, accepted receipt and first-LIVE completion had not yet been verified.
This dispatch is saved-only recovery, not a third fresh initial producer run.

Read-only execution-control verification at **11:17:56 JST** found the existing
backup automation enabled, active and set to exact daily 06:22 Asia/Tokyo, with
next occurrence December 6 at 06:22 JST; its recorded re-enable update was
December 5 at 08:27:21 JST. Free-runner workflow 356761626, critical watchdog
372006886 and morning wake 438067271 were all active. The private
`g11-daily-runtime-approved` ref still resolved to
`d82ac5fc8aa785fdc68465f8264948113dc52c5a`. This verification changed no control
and does not substitute for actual publication or next-day execution evidence.

### December 5 actual saved-only publication; continuation pending

Delivery run47466928634 completed its saved-only publish step successfully.
The independent [date-specific public GET](https://g11-race-lab.higatatsunori2.chatgpt.site/api/g11-feed?date=2026-12-05)
at **11:29:45 JST** verified the accepted feed and actual server receipt time
of **11:28:59.828 JST**. The returned body SHA256 and `x-g11-feed-sha256` both
equaled `175b71224e9e95df3efd9d2ada6a5f6227e93b088c776de16e764034f5f152de`.
The accepted source wire SHA256 in `x-g11-source-feed-sha256` was
`353032ff98d5d57db2b4f9fffd0f1164488b61cba0c40b166f61accf0f6ebc7a`.

The public feed contained 166 schedule rows and **129 admitted saved P3/V53
pairs**. Every admitted pair was received before its deadline; the admitted
deadlines range from 11:44 to 22:45 JST. These are the actual publication
counts, distinct from the earlier 135-pair audit projection. Original saved
prediction timestamps and LOCKs were retained. The source run remains
47455755607, identifying the original saved predictions, while 47466928634
identifies their saved-only delivery; the private source remains exact
`d82ac5fc8aa785fdc68465f8264948113dc52c5a`.

The accepted feed is `SAME_DAY_RESCUE_BOUNDARY` / `TODAY_RESCUE`, with all 166
rows formally excluded, zero formal or research samples, no current-day
`daily_runtime`, no WILD/TRUE display and no canonical MORNING promotion.
Actual public delivery is now proved. The delivery wrapper independently
reported `SAVED_RESCUE_DELIVERY_VERIFIED` at **11:29:11.940 JST**, including the
actual accepted receipt time, all 129 admitted predictions received before
their deadlines, and `prediction_executed=false`.

The archived [saved-only delivery job](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47466928634/job/145505972817)
also proved exact full encrypted checkpoint save and physical SHA256 readback:

- Before publication, `g11-state-v4-published-2026-12-05-47466928634-1-checkpoint`
  passed `G11_PUBLICATION_STATE_READBACK` at **11:28:21.449 JST**.
- After delivery, `g11-state-v4-published-2026-12-05-47466928634` passed the same
  full-state readback at **11:32:07.597 JST**, including the verified delivery
  receipt.

Only after that postdelivery readback did the first-LIVE handoff report
`DISPATCH_ACCEPTED` at **11:32:17.348 JST**, with one dispatch attempt.
The actual [LIVE child47468130065](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47468130065)
was created in that same second as `LIVE-predeadline-2026-12-05`, attempt 1,
on the same reviewed main `15ae58a0fb603e5d311d3f6b4ccbc282d1eb938e`.
The saved-only delivery job completed successfully at **11:32:20 JST**.
A successful dispatch is not recorded as completed LIVE work; the first
child's substantive failure is recorded below.

### December 5 first-LIVE authority bootstrap failure

The completed [first-LIVE job145509938776](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47468130065/job/145509938776)
selected the exact parent prepublication checkpoint
`g11-state-v4-published-2026-12-05-47466928634-1-checkpoint` at **11:32:40.594 JST**
and explicitly verified the selected restoration at **11:33:29.918 JST**.
The existing checkpoint rank prefers this attempt-suffixed complete state to
the same parent's no-suffix postdelivery cache. This is verified parent
linkage, not evidence of a completed LIVE cycle.

At **11:36:01.938 JST**, the outer runtime entry stopped with
`G11_RELAY_AUTHORITY_BOOTSTRAP_FAILED:DAILY_AUTHORITY_FILE_MISSING` and exit 1.
No successful LIVE runtime audit, new LIVE LOCKs, LIVE delivery receipt or
LIVE POST was produced. The failure occurred before the typed continuation
completed; the accepted 129-pair saved publication remains valid and was not
replaced by this run.

The subsequent salvage eligibility check at **11:36:08.671 JST** verified the
same typed boundary
`dbc79312db0862726318f1ec57416bfa242305c70a3d46ee95adccb238945c71`, without
state mutation, and expressly reported `morning_complete=false`,
`canonical_morning_promoted=false` and `operation_success_proven=false`.
The job retained salvage state as `g11-state-v3-2026-12-05-47468130065` at
**11:37:25.195 JST**. Its publication/readback and rescue-continuation steps
were skipped. GitHub nevertheless reported the runtime step, job and run as
successful: the runtime step uses `continue-on-error` to allow checkpoint
salvage, while the final failure-propagation condition excludes every
PREDEADLINE run and its optional-failure classifier exits successfully.
The classifier logged `G11_PREDEADLINE_OPTIONAL_UNAVAILABLE=CRITICAL_CHECKPOINT_RETAINED`
at **11:37:25.277 JST**; this did not prove that a new critical LOCK or LIVE
publication had completed. The job ended at **11:37:28 JST** and the run's
reported success was updated at **11:37:29 JST**.

This is a substantive continuation failure despite the green GitHub status.
Automatic LIVE continuity remains unverified and unresolved. Recovery must
retain the existing saved baseline and parent protections, repair the outer
typed entry and failure classification, and verify a subsequent actual LIVE
cycle before continuity can be recorded as restored.

The narrow repair in [PR284](https://github.com/tatsuuut/-g11-official-data-relay/pull/284)
was prepared at head `002e0f87e2a7d1f6f4f74d01724cb5c2a66272b7`, tree
`00868b9d51b284c5fc077be67d4994d67e0f6e14`. It enters the fully verified typed
rescue scope before compatibility imports can activate the retained package's
ordinary CLI authority bootstrap, and restores the real arguments before
continuation work. The existing terminal outcome gate now propagates typed
missing-MORNING PREDEADLINE runtime failures after salvage, while the normal
optional PREDEADLINE classification remains unchanged.

The targeted local suites passed **26 tests without skips**, including nine
native cold-entry tests against the exact retained package/bootstrap code and
an explicit reproduction of the former failure. Parsed workflow comparison
confirmed that only the two reviewed terminal failure predicates changed;
schedules, concurrency, default inputs, checkpoint salvage and dispatch
behavior were preserved. Public-surface and diff checks passed. Hosted
[CI47469691669](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47469691669)
subsequently failed in a historical test seam that mocked `run`, after the
outer scope moved its call to `_run_delayed_predeadline`. The failure did not
identify a new production execution error. A one-line fixture correction
mocks that actual entry point while retaining every adapter-active assertion;
the production repair was unchanged.

The updated PR284 head is `ae44c32978eb08ea9c178aa13aeeb52d90303d8a`, tree
`a5c9148f192d3f2679b585de3b261616a1490e4b`. The expanded targeted local suites
passed **41 tests without skips**. The hosted recheck is pending; these code
and test results do not establish successful actual LIVE continuity.

The final-head recheck is [CI47470046524](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47470046524),
with contract job145516143366 still running its checkpoint tests at this
observation. A further read-only control check at **11:53:22 JST** confirmed
the existing backup automation enabled and active on exact daily 06:22
Asia/Tokyo, next scheduled for December 6; free-runner 356761626,
watchdog 372006886 and morning-wake 438067271 remained active, and the private
approved ref remained `d82ac5fc8aa785fdc68465f8264948113dc52c5a`.
No free-runner was queued, in progress, requested, waiting or pending at that
check. No control was changed, and actual LIVE continuity remained pending.

The final-head CI47470046524 subsequently **passed**, including the mandatory
66 missing-MORNING lifecycle/cold-entry tests, 36 saved-audit/projection tests
and 15 saved-delivery tests, without skips in those affected suites. PR284
merged as `745c8a23f5d1ead5b8cbf736e7ca4523133ae294`, retaining reviewed tree
`a5c9148f192d3f2679b585de3b261616a1490e4b`.

The corrected [LIVE run47470437651](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47470437651)
was dispatched once on that main, with both `created_at` and `run_started_at`
at **11:56:37 JST**; it was observed in progress at **11:56:53 JST**.
Its runtime job is 145517474332: event `workflow_dispatch`, attempt 1, phase
`predeadline`, date `2026-12-05`,
with both fresh-parent and saved-only initial-delivery inputs false. This is
the saved typed continuation, not another initial prediction producer or
another initial saved-only POST. Its actual runtime, public LIVE receipt,
checkpoint and subsequent continuation remain to be verified; this dispatch
does not close the failed first-LIVE incident.

### December 5 corrected LIVE publication verified

The independent date-specific public GET at **12:04:31 JST** verified source
run47470437651 and an actual server receipt of **12:03:55.212 JST**. The public
body SHA256 was
`e9da0a286f4e1c18e7fed6d4d5190bee3443607cf58d5aba3f61f6e3695439ff`;
the accepted source wire SHA256 was
`aee2c3656a0ac04ec4fb1b21f0c1c9d78e52b299887a37bdd23a499cc71cd90f`.
The feed contained **two P3 LIVE and two V53 LIVE predictions across two
races**, and every one was received before its race deadline. The original
129 saved MORNING pairs, protected P3 fields, V53 MORNING projections and
typed boundary were unchanged. Formal and research sample counts remained
zero.

The public proof retained these original input-capture and saved times
(all times JST on December 5):

| Race key | Engine | Input captured | Prediction saved | Deadline |
| --- | --- | --- | --- | --- |
| 20261205-02-04 | P3 | 12:00:57 | 12:01:04.214687 | 12:06:00 |
| 20261205-02-04 | V53 | 12:00:47 | 12:00:57.595332 | 12:06:00 |
| 20261205-18-04 | P3 | 12:00:37 | 12:01:05.914953 | 12:05:00 |
| 20261205-18-04 | V53 | 12:00:27 | 12:00:57.828022 | 12:05:00 |

This proves actual corrected LIVE publication, rather than relying on a
normalized workflow conclusion. Complete postdelivery checkpoint readback
and the next continuation handoff remain pending at this observation; the
automatic chain is not yet recorded as fully restored.

The live Site UI was independently inspected at approximately **12:05 JST**.
It showed 129 admitted races and two successful P3 LIVE races. The selected
Toda 4R detail displayed the V53 LIVE 17-point prediction saved at 12:00:57 and
the P3 LIVE 12-point prediction saved at 12:01:04, alongside the retained
14-/16-point original MORNING displays from 09:48:02 and their comparison.
The useful Site tab was left for review. At **12:05:56 JST**, the workflow's
complete postdelivery save/readback step was still in progress.

The archived [corrected LIVE job145517474332](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47470437651/job/145517474332)
subsequently proved the complete cycle. It restored the exact saved parent
prepublication checkpoint at **11:57:39.022 JST**, selected
`SAVED_MISSING_MORNING_RESCUE_CONTINUATION` at **11:59:24.800 JST**, and reported
`SAME_DAY_RESCUE_COMPLETE` / `PREDEADLINE_RESCUE` at **12:01:15.980 JST**.
MORNING, models and normal snapshots were all reported immutable, and
`CANONICAL_MORNING_PROMOTED` remained false.

The native LIVE delivery receipt passed at **12:04:01.813 JST**, matching the
two P3 and two V53 public predictions and the exact source wire hash above.
The late V53 candidate `20261205-21-08` was withheld. Both accepted races
still reported `five_minute_target_met=false`: publication before the final
deadline is proved, but the intended five-minute lead target was not met.
The native receipt's server-readback margins were 118.187 and 58.187 seconds;
the independently observed server acceptance time was earlier at 12:03:55.212.
These are server acceptance/readback proofs, not device-arrival guarantees.

Both complete encrypted checkpoint readbacks passed with physical SHA256
verification:

- `g11-state-v4-published-2026-12-05-47470437651-1-checkpoint` at
  **12:03:47.182 JST**, before the LIVE POST.
- `g11-state-v4-published-2026-12-05-47470437651` at
  **12:06:39.288 JST**, after the verified LIVE delivery receipt.

The final Site readback passed at **12:06:39.939 JST**. The existing heartbeat
then reported `DISPATCH_ACCEPTED`, one attempt, at **12:06:43.986 JST**, and
the actual [next child47471393639](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47471393639)
was created in the same second on main
`745c8a23f5d1ead5b8cbf736e7ca4523133ae294`. The corrected run completed
successfully. Its actual LIVE publication, full persistence and automatic
next dispatch are now proved; the next child's restored source and runtime
outcome remain pending verification.

### December 5 closeout scope at 12:08 JST

The verified recovered scope is **129 saved MORNING pairs and two paired
P3/V53 LIVE race updates**, with the original MORNING predictions, typed
boundary, model bindings and nonformal classification preserved. The P3
candidate for `20261205-21-08` was held with `RAW_FEATURE_RACE`; its V53
candidate was withheld after the deadline. Neither held candidate is counted
as published. Both accepted LIVE races arrived before their final deadlines,
but neither met the five-minute lead target.

The automatic next child47471393639 was in progress at **12:08:09 JST**, and
its restore gate had passed by the 12:08 observation. Its own selected cache
key and runtime outcome had not yet been independently verified. The
completed corrected cycle and an automatically started next cycle are proved;
this closeout does not claim successful LIVE coverage of every race,
five-minute publication performance, completed NIGHT settlement, or successful
execution of the next morning's scheduled run.

# 2026-12-05 13:03 JST: LIVE 品質不足の訂正と修復確認条件

12:08 JST 時点で証明できたのは保存済み MORNING 129 組の公開、最初の
P3/V53 LIVE 2 組の公開、および次の continuation 起動までだった。
継続的な締切前公開の品質を確認したという意味にはできない。
13:03:01 JST の実 Site GET では締切経過 26 レース中 16 レースに P3 LIVE がなく、
その後も旧経路の新規公開はすべて既存の T-5 読み戻し目標を外していた。

観測した具体的な失敗は次のとおり。ジョブの success を品質判定に代用しない。

| 実行 | 対象 | 実保存・締切・公開の証拠 |
| --- | --- | --- |
| `47471393639` | `20261205-22-04` | P3 保存 12:10:56.863722 JST、締切 12:13、公開前全量保存の読み戻し 12:13:37.021。P3/V53 とも締切後公開ガードで保留。 |
| `47475679310` | `20261205-21-10` | Site 読み戻し 13:01:59.081 JST、締切 13:02。残り 0.919 秒、T-5 は未達。 |
| `47476662436` | 直前更新 | 13:12:47.627 JST の公開記録は新規 P3/V53 とも 0。後続起動は成功しても更新品質は回復していない。 |

原因は初期 MORNING の再生成や予測モデルではなく、この救済継続経路の実装にある。
通常経路の T-10 取得と早期の完全差分保存を通らず、T-7 の 1 回の取得後に
約 4.6 GB の公開前保存と公開後保存を直列実行していた。取得間隔は約 9～11 分、
保存後も公開まで 129～168 秒を費やしていた。さらに、ライブラリとして読み込んだ
旧初期救済処理が、保存済み MORNING の特徴量復元にも「締切まで 2 分以内を除外」
するフィルターを適用し、P3 の `RAW_FEATURE_RACE` 保留を生んでいた。
これは今回の直前欠落の原因であり、最初の朝スケジュール不実行の原因や操作者を
証明するものではない。

修正は次の境界を維持する。

- 検証済み全量保存を物理的な基点として保持し、全ファイル・ディレクトリの一覧、
  全変更バイト、元の保存時刻を含む累積差分を別の型で保存する。準備完了だけでは
  公開を許可せず、ローカル暗号文を除去して正確な遠隔保存を読み戻し、認証・完全復元の
  検証を通した場合だけ `ready=true` にする。通常の formal authority は作らない。
- 元のソースを検証した T-10 取得・3 つの受領時刻検査を使用する。保存済み T-7 計画、
  実時刻、要求台帳、拒否・再取得制限、元の予測関数、締切後保存禁止を維持する。
- P3 LIVE の保存済み特徴量復元だけに元の native builder を渡す。旧初期 MORNING 用の
  グローバルフィルターは変更せず、処理終了・例外時とも元へ戻す。
- 最初の公開とその保存記録の検証後、同じ実行で 1 回だけ未使用取得枠を処理する。
  初回と後続の課金対象ソース取得枠は合計 8 を超えない。HTTP の拒否・内容不備による
  試行には、別途既存の native 台帳・待機制限が適用される。枠をリセットしない。
- 後続取得に失敗した場合は、実取得・拒否・待機状態を完全保存し、その遠隔読み戻しを
  確認してから継続する。失敗した後続予想は公開せず、実行結果の failure を隠さない。
- 元の全量 tar で秒単位へ丸められた既存時刻は、認証済みの基点に含まれる同一ファイル・
  同一保存記録だけに限定して照合する。元の保存記録は変更しない。新規 LIVE の時刻は
  その精度のまま厳密に検証する。

反映前の局所検証では、新規 48 テストが実 AES256_OCB、native 親検証・取得・保存・要求台帳を
使用して通過した（skip 0）。Site 応答と予測値を合成した保存試験と、元の取得・特徴量処理の
試験は明示的に区別している。全私有ソースを用いる hosted CI と、本番の連続実行の
公開時刻の確認は別の必須確認であり、局所試験だけを運営復旧の証拠にはしない。

復旧判定では、対象となる各レースについて取得機会の間隔、取得・生成時間、保存から
Site 読み戻しまでの時間、T-5 到達、公式入力による保留、技術的取りこぼしを照合する。
GitHub の新規実行準備時間と 8 枠を使い切る同時刻集中は残る制約であり、
最初の 1 組の公開や次回起動だけで全件の継続成功を宣言しない。

## 2026-12-05 13:58 JST: 修正反映と実運営の確認範囲

[PR286](https://github.com/tatsuuut/-g11-official-data-relay/pull/286) を
**13:58:35 JST** に main `6e07d67404f78f9a440b805f2667634407d42ea1` へ反映した。
最終 head は `4f91545f34973e98629980056dde42ccfb203efa`、検証した tree は
`1d32983a33d2ab9924f5702b4eb05411e0c8bf1b`。アップロードした全ファイルの
Git blob と tree が、ローカルで確認したものと一致することを照合した。

初回 CI `47480676453` は、追加したハイフン付き step ID を既存の条件式試験が
Python の引き算として評価したため失敗した。そのまま反映せず、試験の ID 解決を
修正し、公開・読み戻し・公開後保存・途中失敗時の全量保存が欠けた場合に
continuation を拒否する検査を追加した。この訂正で本番の許可条件を緩めていない。

最終 [CI47481057117](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47481057117)
は必須 2 job とも success。完全な private source
`d82ac5fc8aa785fdc68465f8264948113dc52c5a` を checkout した必須 lane は、
既存 lifecycle 66 件、新規保存・warm・T-10・特徴量 48 件、保存状態検査 36 件、
保存済み公開 15 件の **計 165 件が PASS、skip 0**。先に失敗した継続条件を含む
73 件も hosted private integration で skip 0 の PASS だった。
既存の別目的の条件付き suite まで skip 0 だったという意味ではない。

反映時に別の validation concurrency group で走る freeze-push dry-run
`47481401103` は、`candidate-dry-run` が呼ぶ通常の native audit に対して
`DAILY_AUTHORITY_FILE_MISSING` で拒否された。これは正式な MORNING authority を
要求する検査であり、当日の非正式境界を正式 authority へ昇格させて通してはいない。
その job の runtime と公開は実行されず、稼働中の LIVE continuation は継続した。
この補助 dry-run の failure は必須 PR CI の成功、typed LIVE 本体の結果と区別する。

13:50:40 JST の公開 GET は source run `47479670679`、累積 P3/V53 LIVE 各 15 件、
締切経過 39 レース中 24 レースが LIVE ペア未公開だった。元の MORNING 129 組の
保護フィールド、V53 MORNING、救済境界、公開された source SHA と model 識別子は不変。
この公開 GET だけで private model ファイルの全バイトを検査したという意味ではない。本文 SHA256 は
`0d0cba1026ca91656390416b838a3ae7e616f223049c520acd296ce38de7268a`、
stored wire SHA256 は `224a80da40c7c0d5d95e04fecd2edb2647c4add76f16c803966b3d2ee807a44d`。
この時点の欠落を、修正後の成功実績に算入してはならない。

### 修正版実行前に発生した取得先の拒否

旧 head `db16a61` の [run47480529637](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47480529637)
は **13:53:24 JST** に `beforeinfo-20261205-11-08` の取得で `HTTP_403` を記録し、
native の `HOST_PAUSED` と `RETRY_AT_JST=2026-12-05T14:23:24+09:00` を保存した。
`ACQUIRED=[]`、新規公開 0、13:55:54.526 JST の実 Site 読み戻しも累積 15/15 のまま。
公開後全量保存の読み戻しは 13:57:38.714 JST、次 dispatch は 13:57:42.519 JST。
その child `47481330833` は merge 前に起動したため旧 head を保持している。

保存遅延と legacy filter の欠陥は、この後発の HTTP 403 とは区別して記録する。
403 の応答だけから、拒否の内部理由や昨日の変更との因果関係を推定しない。
拒否・待機の記録は次の実行と新しい差分復元にも引き継ぎ、待機を解除する操作や
別経路からの重複取得は行わない。14:23:24 を過ぎれば必ず取得に成功するという
保証もない。修正反映と CI 成功だけでは、新規直前取得・公開の回復はまだ証明しない。

13:51 JST の運営制御確認では、runtime sync、PREDEADLINE critical watchdog、
independent morning wake は active。朝の予備起動
`Automation_65a8e18b5b1081918557e1184a352d0d` も enabled / active で、次回は
**2026-12-06 06:22 JST**。今回の LIVE 修正でこれらの定期起動を停止していない。

### 最初の修正版 LIVE 実行: 保存・公開・次回起動まで確認

[run47482020972](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47482020972)
は **14:05:33 JST** に自動起動し、head `6e07d674` の実運営 job
`145554989164` が success になった。保存済み全量の基点は
`g11-state-v4-published-2026-12-05-47481330833-1-checkpoint`。

| 確認点 | 実ログの時刻・結果 |
| --- | --- |
| Native critical | 14:09:32.211 JST 開始、14:09:44.422 JST に結果出力。`CAPTURE_STAGE=critical`、`CAPTURE_BUDGET=8`。 |
| 取得状態 | `ACQUIRED=[]`、新しい retry なし。元の `HOST_PAUSED` と **14:23:24 JST** を保持。`MORNING_IMMUTABLE=true`、`MODELS_IMMUTABLE=true`。 |
| 公開前差分 | `g11-state-v4-rescue-delta-2026-12-05-47482020972-pre`、約 11 MB。ローカル暗号文除去後の遠隔読み戻し・完全検証 PASS **14:10:38.223 JST**。 |
| 実公開の読み戻し | **14:10:54.728 JST**。新規 LIVE 0、累積 P3/V53 各 15 件。runtime 結果出力から **70.306 秒**。 |
| 公開後差分 | `g11-state-v4-rescue-delta-2026-12-05-47482020972-post`、約 11 MB。同じ完全読み戻し PASS **14:11:58.975 JST**。 |
| Warm | 未使用枠の再取得を許可せず、capture/pre/publish/post をすべて skip。待機中の再取得や warm の連続起動なし。 |
| 次回 | **14:12:02.552 JST** に `DISPATCH_ACCEPTED`。child `47482586517` も同じ修正版 head で起動。 |

14:11:23 JST の独立した公開 GET でも source run `47482020972`、MORNING 129 組、
LIVE 15/15 を確認し、元の公開保護フィールドに変更なし。Site の受信時刻は
**14:10:49.911 JST**。本文 SHA256 は
`60c761868e28d056cc37612355d41184b2f3d116f7f9934262b92c4d5c0e8d00`、
stored wire SHA256 は `d95adbe8ae47565898d9632e9ba63b5ce87e8a0b679414b0d18d586c3965017c`。

公開前後の転送は全量約 4.6 GB から完全累積差分約 11 MB へ減少した。
実公開までの 70.306 秒は旧経路の観測 129～197 秒より短いが、新規取得は待機中であり、
新しい予想の T-5 達成を示す測定ではない。次 child の実差分復元と、待機解除後の
取得・公開を別途確認する必要がある。

旧経路の後半では `47478682837` が 13:32:10.411 → 13:35:27.268 JST
（196.857 秒）、`47479670679` が 13:42:36.227 → 13:45:34.983 JST
（178.756 秒）だった。13:03 時点の先行測定 129～168 秒だけを全期間の範囲としない。

### 次の実行で公開後差分の復元を確認

[child47482586517](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47482586517)
は前回の **post 差分** `g11-state-v4-rescue-delta-2026-12-05-47482020972-post` を
14:12:40.751 JST に読み戻し、同じ完全な基点と組み合わせた
`G11_NONFORMAL_COMPLETE_DELTA_RECONSTRUCTION=PASS STAGE=post` を
**14:16:25.320 JST** に記録した。

Native critical は **14:17:16.645 → 14:17:28.944 JST**。元の `HOST_PAUSED` と
14:23:24 JST をそのまま保持し、取得と retry は 0、MORNING/models の不変性を検証した。
公開前完全差分の読み戻しは **14:18:25.648 JST**、Site 読み戻しは
**14:18:39.380 JST**、公開後完全差分は **14:19:45.906 JST** に PASS。
Warm は再度実行されず、**14:19:50.058 JST** に次の `47483256271` を自動起動した。

14:20:16 JST の独立した公開 GET でも source run `47482586517`、129 MORNING、
15/15 LIVE を確認。元の MORNING 保護フィールドだけでなく、13:50 時点の全 15 組の
P3 `predeadline` と V53 `live` も同一だった。本文 SHA256 は
`d33f16c45804ee45cd8897bf032e8b6573d6a20b074d380eb80f0aaaf19f9cc3`、
stored wire SHA256 は `a04f36cf64cdf4b9796805c711c5bd11f9eca322e69f5a26391936a61bee7cec`。
この GET 時点では締切経過 47 レース中 32 レースがペア未公開であり、過去の欠落は残る。

ここまでで実差分を使う次回復元・公開・自動継続を確認した。一方、この 2 回も取得待機中で、
新規の T-5 公開を証明しない。2 回目の起動から次回 dispatch までは約 7 分 48 秒で、
cold setup と検証の所要時間は引き続き実測する必要がある。

### 14:27 JST の新規公開と、後続公開の受信側契約不一致

[run47483256271](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47483256271)
は保存済みの待機期限後に通常取得を再開し、江戸川 9R (`20261205-03-09`) の
P3/V53 を各 1 件追加した。公開の実読み戻しは **14:27:42.767 JST**、締切は
14:30。残り **137.233 秒**で、締切前だが T-5 は未達。累積は **16/16** となった。
同時点の `20261205-11-09` は native が
`OFFICIAL_WITHDRAWAL_UNSUPPORTED_FIELD_SIZE` と判定しており、予想を補造していない。

同 run の後続取得は最初の 2 枠を引き継いで残り 6 枠で実行した。実際に 4 枠を使い、
`G11_TYPED_WARM_CAPTURE=PASS FIRST_CHARGED=2 WARM_CHARGED=4 TOTAL_BUDGET=8`
を **14:30:54.303 JST** に記録した。新規の `20261205-17-10` と
`20261205-18-09` は native の P3/V53 保存と公開前の完全差分読み戻しまで通過したが、
Site は **14:31:48.257 JST** に `DELAYED_LIVE:SITE_REJECTED:FEED_PRE_RACE_V2_LOCK`
で拒否した。この 2 組を公開実績へ算入しない。

これは今回の修正の統合確認不足による欠陥である。承認済みの取得処理は T-10 の
実入力を受け付ける一方、typed adapter が現行 native LIVE を包む旧
`G11_PRE_RACE_DUAL_LOCK_V2` の FINAL を Site が T-7 以降に限定していた。
18-09 の実取得 **14:30:37 JST**、締切 **14:39 JST** は T-8 分 23 秒であり、
この条件に一致しなかった。取得時刻の偽装、EARLY への付け替え、結果を用いた予想の
作り直しは行わない。後発の取得元 HTTP 403 を、この公開拒否の原因として扱わない。

Warm の失敗後は要求履歴・待機状態・保存済み予想を全量
`g11-state-v4-published-2026-12-05-47483256271` に保全し、実遠隔読み戻し
`G11_PUBLICATION_STATE_READBACK=PASS` を **14:34:41.929 JST** に確認した。
**14:34:46.433 JST** に次 run `47484545129` を起動し、元の job は **failure**
のまま終了した。失敗を success に置き換えていない。

### 14:39 JST の再拒否と、16:39 JST までの取得待機

[run47484545129](https://github.com/tatsuuut/-g11-official-data-relay/actions/runs/47484545129)
は直前の全量保全を選択して復元した。**14:39:40 JST** の
`beforeinfo-20261205-08-10` が `HTTP_403` となり、native の既存再拒否制御が
`HOST_PAUSED`、`RETRY_AT_JST=2026-12-05T16:39:40+09:00` を設定した。
要求台帳には前回要求開始から 542 秒、直前 60 秒の要求 0、直前 10 分の要求 2、
`Retry-After` なしが記録されている。これだけで取得元の拒否理由は断定しない。

この run の新規取得・公開は 0。実公開の読み戻しは **14:41:04.591 JST** に
16/16 を確認し、拒否された 17-10 と 18-09 は両エンジンとも
`not_published_after_deadline` に移った。失効した 2 組を後から公開し直さない。
公開後差分の検証は **14:42:12.780 JST**、次回自動起動は
**14:42:16.660 JST**。待機中の warm は実行しなかった。

**14:48:05 JST** の独立した公開 GET でも source run `47484545129`、
MORNING 129 組、LIVE 16/16 を確認。初期 MORNING の保護フィールドと、13:50 時点で
公開済みの 15 組の LIVE の変更はなかった。締切経過 54 レース中、LIVE ペア未公開は **38 レース**。
本文 SHA256 は `3cfab668536e6db06545e79a18bf64e92d84da03cf1be47e93c601171f01ec4c`、
stored wire SHA256 は `d8b3bf74f71a72862e06af60611c2b2d631098e59cd747f641ae37efc3c52a83`。
この状態は復旧完了ではなく、取得元の待機と Site 契約修正が残る状態である。

後続 `47485178585` は、この全量保全と `47484545129-post` の完全差分から
**14:46:33.510 JST** に復元を検証した。Native は待機を **16:39:40 JST** のまま
保持し、新規取得・retry・warm は実行しなかった。実公開読み戻しは
**14:49:29.685 JST** に 16/16、公開後差分は **14:50:59.852 JST** に PASS。
**14:51:05.205 JST** に `47485906231` を起動し、保存済みの拒否制御を保ったまま
自動継続している。待機解除予定時刻は取得成功や T-5 公開を保証する時刻ではない。

### Site 受信契約の限定修正と完全な LIVE／NIGHT 検証

Site の公開中 version 558、source `e8bdc9976c500f90e49f38ef34047ce0816f660a`
を正規の source helper で開いた。修正は `worker/g11-feed.ts` の受信検証に限定する。
`validateDailyAuthority` 通過後、実際に受理済みの **12月5日** の missing-parent 境界、
authority `dbc79312...`、source d82、model set、official input、親 authority／provenance、
P3 version が一致する場合だけ、外部から同名で作れない private Symbol の文脈を発行する。

対象行でも CURRENT_GROWTH_P3／PASS、非正式・研究対象外、MORNING／snapshot の結合と
保存順序を照合する。旧 dual-lock を除いた読み取り専用 view を既存 `p3LiveLock` に渡し、
native confidence-V2 のレース・日付・買い目の順序・点数・SHA・締切前保存を独立に検証する。
この検証を満たす FINAL の取得下限だけを T-10 とする。元の受信データ、実時刻、予想、
snapshot、canonical serialization は書き換えない。

従来 FINAL の T-7、EARLY の T-12 以上／T-7 未満、WILD の時間条件、締切前という上限、
MORNING／既存 LIVE の不変性は維持する。同じ固定済み証拠を NIGHT でも検証できる。
この変更を任意の日付・ソース・モデルへ拡張していない。

新規 `tests/g11-dec5-native-live-window.test.mjs` は **10/10 PASS、skip 0**。
実公開本文 166 行／MORNING 129 組／LIVE 16 組をそのまま圧縮 fixture とし、展開後
SHA256 `2c653722ffbc0d55fa287eb013cd90f89bb30a78d89d17b7a236d1312caeedd2` を固定した。
追加した 17-10／18-09 は native の実 schema を使った **合成試験データ**であり、
取得できていない失敗 warm の実 payload を再現したものとは扱わない。

検証には LIVE delta の実組み立てから完全 feed 判定、authority と各不変性判定、
canonical target SHA、T-10 ちょうど／その 1 ms 前、締切以後、native proof 欠落、
ソース・親・モデル・日付の取り違え、通常 authority の T-7、EARLY の境界を含む。
結果専用 NIGHT は同じ固定済み T-10 証拠を保持して完全な commit 検証まで通過した。
既存 P3 の文章や V53 の snapshot を内部整合性が保たれるように改変したケースも、
単体の feed 形式判定を通過した後で既存 LOCK 互換性と delta 受付が拒否することを確認した。

修正前 source の worker（SHA256
`f7d50c30d5ec65559349e5cc880e425b604e0103a7c82e4f64ff52ffd280fa50`）に同じ混合 fixture を
渡すと `FEED_PRE_RACE_V2_LOCK`、修正後は PASS となることを独立に再現した。
修正 worker SHA256 は `1e228f7c7547a6e4a85ba8466339ff6cdc17f3ef82881b4bd6f43eb9d3257a9f`。

既存回帰 18 ファイルの実行は 161 PASS、過去日の fixture 未提供による skip 3 と
起動失敗 1、終了コード 1。起動失敗は `G11_NIGHT_TEST_FIXTURES` 未設定による
`undefined/before_1016.json` の ENOENT で、アサーション失敗ではない。
fixture 不足の 4 経路を成功扱いにしていない。今回の完全 LIVE／NIGHT 経路は新規の
固定 fixture で別に検証した。型検査・本番ビルドと独立したコード／試験範囲のレビューも
実施した。これらは公開先へ反映した後の新規実レース受理や T-5 達成とは別の証拠である。

今後、取得窓または投影形式を変更する際は、取得・保存側だけの試験では完了としない。
既存公開データとの混在 delta、受信側の完全検証、実 Site の読み戻し、次回復元と NIGHT
までを照合する。失敗した公開と失効したレース、未達の T-5 は記録から消さない。

### Site version 559 の反映と、反映直後の確認範囲

正規の source helper で最終ソースを再 build し、追加 10 テストを再実行して
10 PASS／skip 0 を確認した同じソースを commit／push／package した。
source は `a106feaa06c031d3b117ba02522f2b5e6fa3a00e`、release は
`g11-source-f26be80ca8f6eb881514fa74`。公開先、public audience、既存 D1 binding、
環境設定 revision 1 を保持し、Site **version 559** を
**2026-12-05 14:57:42.949 JST** に native deployment `succeeded` で反映した。
deployment ID は `appgdep_6b13a7c9c86c81918a6b3b7e24dcbe47`、archive SHA256 は
`f462dd75371213f34d6d8c8c0b1de9a3c3891a01bedf54d33c38adbb46e0d1d3`。

**14:58:06 JST** の独立した公開 GET は source run `47485906231`、MORNING 129 組、
P3/V53 LIVE **16/16**。初期 MORNING 全保護フィールドと、14:29 時点の既存 **16 組すべて**の
P3／V53 LIVE が同一だった。本文 SHA256 は
`0ad152b71a07b16e69c2569df5500b1f6dc0ccee9f22e6e394a1ef439eaee9c6`、stored wire SHA256 は
`bbe2cb96568d207a24398d34deb57819ca91298091faf2d303e67df56c5e262e`。
この時点で締切経過 56 レース中、LIVE ペア未公開は **40 レース**だった。

公開 UI も上記の新 release を表示し、救済 129R／P3 直前 16R を確認した。
江戸川 9R を展開し、P3 の直前 **15 点・14:26:33 保存**、V53 の直前
**17 点・14:26:28 保存**を実際に表示できた。これは既存の保存予想であり、今回の
version 559 で新たな直前予想が生成・公開された証拠ではない。

`47485906231` の実読み戻しは **14:57:46.317 JST** だが、Site の受信時刻は
**14:57:42.128 JST** で deployment 完了より 0.821 秒早い。そのため、この POST を
修正版受信処理の実運営成功の証拠に算入しない。公開後差分は **14:58:58.652 JST**、
次回 `47486541733` の自動起動は **14:59:02.808 JST** に確認された。
この後の実 POST、待機明けの新規取得と T-10 受理、実 T-5 の達成は別に確認する必要がある。
