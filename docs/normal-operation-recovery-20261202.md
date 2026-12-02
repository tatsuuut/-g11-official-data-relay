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
