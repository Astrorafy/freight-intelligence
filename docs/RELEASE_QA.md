# FreightIntel V1.0 pre-release QA

## Phase 11.1 branding review

The FreightIntel logo, favicon, subtitle and tagline reuse the existing dark palette. Chrome rendered all nine workspaces from a fresh keyless demo at desktop width. Each workspace also loaded at 390 px without document-wide horizontal overflow or JavaScript page errors. The capture session saved a fictional, review-only fuel comparison and a separate what-if scenario using the archived trip. The checked-in screenshots contain fictional company records and dated public-provider evidence.

Local verification passed 68 Python tests, four JavaScript tests, JavaScript syntax checks and Python dependency checks. [Screenshot gallery](../README.md#workspaces) · [Draft release notes](RELEASE_NOTES.md)

**Audit date:** December 10, 2026 (Québec time)

**Original audit decision:** Hold the V1.0 portfolio tag until the three release blockers below are closed. The scope remains the local Québec pilot and decision-support portfolio. V1.0 publication remains on hold after Phase 10.1.



## Phase 10.4 final release acceptance

**December 14, 2026 (Québec time). Verdict:** The staged V1.0 candidate passes local acceptance for a professional portfolio release. Hold the tag until the hosted Release checks workflow passes after an authorized push. V1.0 has not been published.

| Gate | Result |
| --- | --- |
| Clean installation and demo | A clean export of staged Git files installed the V1.0 package in separate Windows environments on Python 3.11.18 and 3.14.5. Both initialized the packaged keyless demo. |
| Automated suites | All 68 Python tests passed on each interpreter. All four Node tests passed. JavaScript syntax and staged whitespace checks passed. |
| Release CI | The workflow covers Windows and Ubuntu on Python 3.11 and 3.14, installation, tests, keyless demo, dependency auditing and a redacted history scan. Actions and the Gitleaks archive are pinned. Actionlint passed locally. Hosted runners have yet to execute this candidate. |
| Dependencies | Both environments passed `pip check`. A strict pip-audit check of each resolved runtime package set returned no known vulnerabilities. The public GitHub advisory lookup returned no matching reviewed advisory for the vendored Leaflet 1.9.4. These checks reflect the tested versions and public advisory data available on the audit date. [pip-audit](https://github.com/pypa/pip-audit) · [GitHub Advisory Database](https://github.com/advisories) |
| Git history and credentials | Gitleaks with full redaction reported no findings across the two reachable commits and the staged diff. The staged release excludes local operational data and credentials. [Gitleaks](https://github.com/gitleaks/gitleaks) |
| Rendered browser | All nine workspaces opened from the installed keyless demo at 1440×900 and 390×844 with no page-wide horizontal overflow or captured console errors. Road Intelligence displayed the experimental disclosure and **No verified option**. |

Automatic restriction-aware rerouting remains experimental. HeiGIT accepted the authenticated polygon request and returned the same already-avoiding geometry. The tested baseline did not trigger automatic rerouting, and fresh road screening still required review. This limitation is disclosed in the README and Road Intelligence. The release scope is local portfolio decision support. [Authenticated routing evidence](#phase-103-live-routing-validation) · [Release checks workflow](../.github/workflows/release-checks.yml)

## Phase 10.1 remediation status

All three critical findings were corrected and verified locally on December 10, 2026. No release was tagged or published. The findings below are retained as the original audit record.

| ID | Status | Supporting evidence |
| --- | --- | --- |
| V1-01 | Fixed locally | Application, static assets, demo fixture and tests are tracked in the Git index. Exported only Git-indexed files into a new directory, installed the package in a new Python environment and passed all **66 tests**. The installed demo command produced fresh SQLite files without a routing key. The browser showed **Demo archive**, **Saved results mode**, two routes, four comparisons and the fictional shipment and fleet records. The package carries the public archive excerpt and attribution. Credentials, raw provider bodies, private records and generated SQLite databases are excluded. |
| V1-02 | Fixed | Automated API checks saved a stop with a null, an empty and a nonempty access note. All retained unverified access and review-only status. In the clean installed browser, a blank access note saved a manual fuel comparison with CAD 0.89 estimated net savings, **requires review** and the explicit unverified truck-access notice. |
| V1-03 | Fixed | Separate core passage coverage and required hazard completeness now drive the display. Tests verify that 100% core coverage with missing wind gust cannot qualify for verification, partial evidence preserves known flags, and legacy saved rows are downgraded on read without rewriting SQLite evidence. In the clean browser, GDPS intervals with missing precipitation or gust showed **Hazard exposure unknown**, the route retained **No verified option**, and no favorable departure appeared. Past departures show **Historical departure** in the affected planner and analysis views. |

The requested retry repeated the package installation from a second clean Git-index export. All 66 tests passed again, and the browser repeated the keyless demo, unknown GDPS hazard, no verified route, and blank-note fuel checks successfully.

### Remaining limitations and release gates

- The demo uses dated routing and weather excerpts. Road screening was unavailable in that replay. A live authenticated true-ban avoidance control remains open under V1-04. The demo must remain review-only.
- GDPS core coverage describes matched temperature and total precipitation intervals. Missing required hazard fields block verification. Numeric GDPS visibility is outside the current adapter scope. Hourly flags apply to assessed condition text.
- Company records and fuel prices are fictional. The package carries no live station-price archive. The demo uses an optional online basemap, and a new live trip requires the user's server-side routing key.
- Narrow-screen overflow, slow-job recovery, final release CI and dependency checks remain open. No comprehensive refinement was undertaken. [Keyless demo instructions](../README.md#try-the-keyless-portfolio-demo) · [Demo source licences](DATA_SOURCES.md#keyless-demo-evidence)


## Phase 10.2 usability verification

The dark theme, layout hierarchy, source data and decision rules were preserved. Browser testing used the keyless demo at **1440×900** and **390×844** in all nine workspaces. No workspace exceeded its viewport width. Wide tables and the shipment calendar scroll within labelled, keyboard-focusable regions. The mobile Workspace selector uses the same destinations as the desktop sidebar. Navigation and the skip link focus the workspace heading, and changing a route or departure with the keyboard retains focus in the comparison selector.

| Finding | Status | Evidence |
| --- | --- | --- |
| V1-05 Historical departures | Addressed | The planner, scenario selectors and fuel workspace identify historical departures and archived demo evidence. Forecast freshness stays separate from departure status. Unknown hazards still show as unknown and Road Intelligence retains **No verified option** where checks are incomplete. Shipment forecast labels distinguish historical evidence, missing exposure and evidence needing refresh. |
| V1-06 Responsive layout | Fixed | The Planner previously measured approximately 1,285 CSS px of document width at a 390 px viewport. The final mobile sweep had no page-wide horizontal overflow. A 671 px calendar scrolled inside its 347 px region. The shipment dialog fit inside the viewport, and a populated What-if comparison scrolled inside its own table region. |
| V1-07 Slow and failed runs | User-facing recovery addressed | The browser shows the current stage, retries transient status failures, and pauses automatic checks after 45 seconds while the server job can continue. A browser session can recheck the same job after reloading. If the status is unavailable after a restart, the interface directs the user to Run history. In a controlled browser test with a simulated provider delay and failure, navigation remained usable, **Check run status** resumed monitoring, and **Review trip inputs** restored the entered CAD 485 revenue. The previous saved comparison remained available in history. |

The refinement also standardizes analytical picker labels and spacing, removes repeated GDPS no-flags wording, adds clearer empty and loading states for Run history, and shows date and time in weather-map popups. Inline text carries verification and uncertainty signals independently of color or popups.

**Verification:** 66 Python tests passed, including the pipeline stage sequence and analytical regressions. Four Node tests passed for progress, the polling deadline, transient failures and lost run status. JavaScript syntax and Git whitespace checks passed. The browser delay and failure were simulated locally. This phase did not retest live HeiGIT latency or rerouting, add persistent server-side jobs, or complete a formal accessibility conformance audit. V1.0 remains unpublished.


## Phase 10.3 live routing validation

**Status:** Partial pass. Authenticated HGV routing, explicit polygon acceptance, road rescreening and bounded spatial controls passed. The run did not demonstrate automatic rerouting around a confirmed traveled prohibition. No candidate passed verification.

The City of Beloeil lists bylaw 1748-00-2018 for heavy-truck circulation. Article 3 and Annex 1 establish the prohibition on rue Serge-Pepin, subject to Article 4's exceptions. The through-traffic test claims no local delivery or other exception. The current MTMD layer corroborated the municipality and bylaw on segment **112435** (stable feature ID `0a3808480b714a96893e088872ae083c`) as **Interdit (sauf livraison locale)**. The city publishes an administrative consolidation. This is a documented portfolio control, with signs, amendments and field conditions still relevant to dispatch. [City regulation listing](https://beloeil.ca/servir/affaires-juridiques/reglements-municipaux/) · [Bylaw and Annex 1](https://beloeil.ca/wp-content/uploads/2019/02/R%C3%A8glement-1748-00-2018_circulation-camions.pdf) · [MTMD trucking network](https://www.donneesquebec.ca/recherche/dataset/reseau-camionnage)

| Spatial control | Observed result |
| --- | --- |
| Prohibited link, rue Serge-Pepin 112435 | Replaying the fresh official centerline into the production matcher returned **excluded** with 250.1 m of sustained overlap. This control tests classification given a known trace. It was neither a drive nor a hosted HGV result. |
| Traveled A-20 link on the two archived provider geometries | MTMD permitted A-20 record 121765 had 1,207.1 m of sustained tight overlap on each route. The nearby A-20 record 122114 had no overlap. These are archived provider geometries matched to the current official layer, not GPS observations. |
| Nearby unauthorized U-turn links 122087 and 124820 | Both archived candidates classified both links as **likely off-path**. Loose overlap was 29.7 m and 28.1 m. Tight overlap was 14.5 m and 12.9 m. |
| Rue Richelieu crossing, MTMD 117965 | The archived route crossed the link at 73.7°. Loose overlap was 16.7 m and tight overlap was 8.4 m. It was below the restriction-list threshold and the crossing heuristic identified brief angled contact. No route was blocked for that crossing. |

### Authenticated run and acceptance decision

Evidence `data/phase103-live-20261210-235332-715031.json` was captured on December 10, 2026 at 18:53 Québec time. The authenticated baseline returned two HGV candidates. Their lengths were 39.17 km and 39.50 km. Each had six road matches requiring review and six likely off-path matches, with no confirmed on-route exclusion. Both baseline geometries stayed approximately 157.7 m from the control polygon. The automatic engine correctly stopped after the initial attempt.

The explicit diagnostic around MTMD segment 112435 returned HTTP 200 and one route. All 203 coordinates matched baseline route 1 exactly. The returned route spent 0 m inside the mask. The fresh official recheck completed with 1,715 trucking records, no invalid geometries and no returned active warnings for the queried area. Six ambiguous road matches still required review. The initial road fetch was also complete and returned 1,820 trucking records. A 100% geometric overlap score on these candidates does not resolve ambiguous link matches.

| Acceptance criterion | Decision |
| --- | --- |
| Confirm a documented prohibition and distinguish the traveled link, parallel links and intersection contact | Pass for the tested controls. The positive trace is an official-centerline replay. Neither baseline drove through the control segment. |
| Send authenticated avoidance and rescreen the returned route | Pass. The explicit diagnostic returned a route and both official road layers were fetched again. |
| Demonstrate automatic restriction-aware rerouting to a distinct route | Not demonstrated. No confirmed on-route prohibition triggered the automatic search, and the explicit diagnostic returned identical geometry. |
| Measure provider responses and exercise failure recovery | Measured. The 401-to-authenticated-success sequence passed. No live authenticated transient failure, retry or backoff occurred. |
| Withhold dispatch readiness on incomplete or uncertain evidence | Pass. The six unresolved road matches on each candidate kept all candidates in review. |

### Response times and failure handling

| Check | Result | Elapsed |
| --- | --- | --- |
| Authenticated baseline HGV alternatives | HTTP 200, snapshot 4 | 0.625 s |
| Authenticated explicit avoidance | HTTP 200, snapshot 29 | 0.510 s |
| Deliberately unauthenticated control before successful authentication | HTTP 401, snapshot 3 | 0.440 s |
| Full authenticated validation session, including both public road checks | 42 recorded HTTP responses | 8.43 s |

The separate public preflight returned 181 MTMD features in 0.44 s and HTTP 401 from HeiGIT in 0.784 s. These timings describe this session and the preflight. They do not establish normal or worst-case provider performance. All **68 Python tests** and **4 JavaScript run-monitor tests** passed. Controlled tests cover the failure states absent from the live run.

### Remaining release gates

**V1-04 stays open for any claim that live automatic rerouting has been validated.** A positive live control must yield an initial HGV geometry that demonstrably traverses a documented restriction, trigger automatic avoidance, and return a distinct candidate that survives official rescreening or an explicit no-suitable-route outcome. Do not force a restriction onto a route that already avoids it. A release scoped to comparison and advisory review can disclose the validated explicit polygon support and the unverified automatic-rerouting case.

Release CI, resolved-dependency and staged-history credential checks remain open under V1-08 and V1-09. Phase 10.3 did not reopen the locally resolved Phase 10.1 blockers. V1.0 remains unpublished.

### Authenticated run protocol

The [local validation runner](../scripts/validate_live_routing.py) re-fetches the official road control, executes the existing five-axle through-traffic corridor search, and records each production attempt. It also sends one explicit QA polygon request around segment 112435 when a valid authenticated baseline exists. This separately checks hosted polygon acceptance even if the provider already avoids the prohibited link. The runner screens returned routes against fresh MTMD trucking records and warnings, checks whether geometry changed and measures any distance inside the mask.

The evidence distinguishes automatic triggering, explicit request acceptance, route differences, spatial rechecks and provider failures. An unchanged geometry would show the request was accepted only if response evidence supports that finding. It would not demonstrate rerouting. Unknown source coverage or unresolved restrictions leave a route unverified. A return from the routing provider alone never establishes dispatch readiness. The current QA runner emits only diagnostic candidates marked **dispatch_ready=false**.

The runner expects a session-local `ORS_API_KEY` and writes its result under `data/phase103-live-*.json`. It stores request timings, safe status metadata, response hashes and public geometry. It excludes the credential, authorization header and raw provider response bodies. The local preflight is `data/phase103-public/preflight.json`. The authenticated report is referenced above. [Hosted routing limits](https://giscience.github.io/openrouteservice/hosted-api-restrictions)

## Critical release blockers

| ID | Finding and evidence | Acceptance check |
| --- | --- | --- |
| V1-01 | **The release source and first-run demo are incomplete.** Local `HEAD` and the cached `origin/main` ref are both `42129fa`. The tested working copy includes later code and tests that are still untracked, including Fleet, Forecast, Fuel, Recommendations, Shipments and What-if modules. The clean keyless browser install starts with no comparison or demo history. Trip, weather, road and financial evidence require an authenticated run or a separately supplied archive. | Stage and review all release source and tests, then verify the release from a fresh clone. Provide a small, consented and sanitized recorded-evidence demo with visible recording dates, or another reproducible keyless portfolio walkthrough. Keep local databases, customer details and credentials out of Git. |
| V1-02 | **Fuel Intelligence rejects a missing truck-access note.** In the browser, a complete manual stop with an explicitly assumed price failed with “Check truck access evidence (maximum 250 characters)” when the note was blank. The browser sends null for an empty optional field and the server expects a string. Adding a note let the same scenario save. Free text such as “no access verified” also suppresses the missing-evidence notice because the engine tests only whether the string is present. | Save the same form with an empty note. Show truck access as unknown and the scenario as review-only. A note by itself must never establish commercial access. Add a rendered regression and a browser-shaped JSON test. |
| V1-03 | **Verification and weather uncertainty can send conflicting signals.** A controlled comparison with missing GDPS gust data, 100% core coverage, and zero matched flags was placed in `within_checked_constraints`, then marked as having insufficient data for trade-off comparison. The pipeline can include that priority in `verified_options`. In the browser replay, some timeline rows with unknown precipitation still said “No flags,” and other rows said “Full coverage” while gust or visibility was unknown. The actual replay correctly had no verified option, but the controlled case shows the eligibility gap. | Separate road/delivery checks, core forecast coverage and required hazard completeness in both data and copy. Missing comparison inputs cannot support favorable exposure or a verified recommendation. Use “Unknown” for unclassified hazards and name any intentionally unassessed indicator. Add cases for missing gust and missing precipitation in the UI and report. |

## Important improvements

| ID | Finding and evidence | Acceptance check |
| --- | --- | --- |
| V1-04 | **Road avoidance still needs a live positive control.** The saved industrial validation returned two routes with complete queried layers and 100% geometric overlap. Both were classified for review, with 12 restrictions requiring review per route in the original report and zero confirmed exclusions. The saved run made one initial request and no avoidance request. A later replay improved separation of adjacent links but still left both routes unverified. Tests cover mocked avoidance and independent rescreening. | Replay a known traversed ban and a nearby off-path control. For a current authenticated rerun, capture a real avoidance request, its returned candidate or rejection, and the independent official-layer result. Until then, describe live avoidance as unvalidated and retain the explicit review-only state. |
| V1-05 | **Past departures can appear current.** The Planner and Weather views can say “Refresh by” for a forecast whose source has not expired even though the selected departure already passed. The QA browser showed this on the archived 16:30 departure after that time. Shipments and What-if have independent historical checks. | Use a consistent distinction between forecast issue age, historical departure and current decision eligibility. In history, keep the original figures and show that they describe a past scenario. Verify at boundaries with a controlled clock. |
| V1-06 | **Narrow layout breaks the page.** At 390×844, the rendered Planner document was about 1,285 CSS px wide. A wide comparison table set the width of the page and the navigation was clipped. Desktop layout and keyboard route selection worked. | Verify at 390 px, an intermediate width and desktop. Keep tables horizontally scrollable within their panels and navigation reachable without page-wide horizontal scrolling. Check focus, zoom, table headings, meaningful map alternatives and empty-state calls to action. |
| V1-07 | **Slow provider runs lack a clear recovery path in the browser.** The planner polls until a job stops reporting `running`. There is no browser wait deadline or stage indicator, and a restart loses the in-memory job record. The day-seven grid can issue up to 160 point requests, with bounded per-request retries. No long live request or load test ran in this audit. | Exercise a timeout, provider rejection, partial success and server restart. Show progress or a clear retry/recovery state, while preserving completed SQLite evidence. Establish a practical measured demo latency budget and keep caps. |
| V1-08 | **The onboarding copy needs verification on supported Windows environments.** The documented `python -m venv` resolved to a Microsoft Store alias on the QA host. Using the installed interpreter, a separate environment installed `.[web]`, started successfully and passed all 61 tests. README still calls the app “Phase 3,” package metadata is 0.1.0, and the clean browser does not teach keyless users how to obtain a demo. | Explain interpreter discovery and the Windows alias, document the keyless walkthrough and what requires credentials, align version wording, then run install and launch checks from a clean checkout. Add CI for at least the minimum supported Python and a current version. |
| V1-09 | **Release security and dependency assurance should be reproducible.** Loopback binding, the Host allowlist, origin checks, payload caps and credential redaction passed targeted checks. The architecture has no login, uses local operational SQLite data, and displays maps with external tiles. Dependency versions are specified as ranges. A full dependency advisory and license review, production threat model and security certification were outside this audit. | Document loopback-only operation and any external requests. Run a dependency advisory scan against the resolved release environment, license/attribution checks and a complete secret scan of the staged release and history. Add release CI checks and keep credential and demo data handling explicit. |

## Optional future enhancements

- Add a project favicon. The clean browser requested `/favicon.ico` and received 404.

- Add a native map legend and a clearer linked segment selection for weather and road drill-down. The table should remain usable without map tiles.
- Add longer-run performance diagnostics and data-retention controls if local run history grows materially. Avoid infrastructure changes for the portfolio release.
- Revisit ensemble forecasts, automated commercial-station access evidence and new corridors only after the deployed pilot has reliable fixture-backed regressions.

## Rendered browser coverage

Tests ran against a separate keyless localhost copy. Operational edits used synthetic QA records, while the map and forecasts came from archived provider runs. A second localhost instance used a freshly installed package and an empty database. The original workspace data remained separate.

| Workspace | Browser checks and outcome |
| --- | --- |
| Overview | Recommendation appeared for the QA shipment. Expanded evidence, impact and uncertainty. Acknowledged and dismissed it, then saw it in History. Empty overview displayed no recommendations and no upcoming shipments. |
| Trip Planner | Loaded an archived run with two routes and six scenarios. Route selection worked from the keyboard and retained focus. Route map, legend and weather controls rendered. Configuration opened, and live Run comparison was disabled with a clear HeiGIT message in keyless mode. The narrow viewport overflowed. |
| Weather Intelligence | Selected a December 17 GDPS scenario and inspected passage intervals, lead time, refresh timestamp and missing fields. The favorable departure section withheld a choice. Found conflicting “No flags” and “Full coverage” copy described in V1-03. |
| Road Intelligence | Road review remained visible, showed unknown mapped overlap for the replay and returned **No verified option**. No current authenticated avoidance call was made. |
| Shipments | Searched to a no-match state, switched to the calendar, opened linked actions and created, duplicated and edited a QA shipment. The duplicate had its own draft and no vehicle assignment. |
| Fleet | Opened vehicle details and fuel inputs, logged an odometer reading, and attempted maintenance over a reserved shipment. The application displayed the overlap error. Correcting the time saved the schedule. |
| Fuel Intelligence | Opened from Fleet and from the Planner, saw saved company values and cached market data, and reproduced the blank-note error. After the workaround, the comparison saved under review and appeared in Finance. |
| Financial Analytics | Displayed the saved trip amount and fuel scenario economics separately, with shared weather context. Empty Finance displayed no comparison and no vehicle records. |
| What-if Analysis | Opened the exact planner scenario, saved price, revenue and hypothetical heavy-snow inputs, and duplicated the result. Verified sensitivity and break-even sections. A fresh install showed a missing-baseline error when attempting to proceed without a selection. |

No JavaScript console errors were captured in sampled flows. This was a targeted desktop plus mobile-width check, not a full assistive-technology or multi-browser conformance audit. Not every destructive workflow or long-duration provider failure was exercised in the browser.

## Analytical, data and operational verification

- **Financial arithmetic.** The archived Planner and Finance both displayed CAD 299.07 profit on the first candidate. In the browser, a 50 L test purchase at CAD 1.50 against a CAD 1.80 reference gave CAD 15.00 gross price savings. The 4 km detour and 10 minutes added CAD 10.59, leaving CAD 4.41 estimated net savings. The hypothetical simulator result increased revenue to CAD 500 and changed diesel to CAD 1.80, producing CAD 409.27 contribution and CAD 110.20 improvement. These are reproducible scenario estimates, not observations or transactions.
- **Weather evidence.** The archive held 100% classified hourly Citypage coverage and 62.5% classified GDPS coverage for four day-seven route/departure combinations. The UI showed day-seven exposure as unknown in the Planner and did not recommend a favorable departure. Six-hour windows, 15 km spatial resolution and missing weather fields remain material limits. [Weather data evidence](DATA_SOURCES.md#phase-6-extended-forecast-validation)
- **Road evidence.** The industrial route archive passed SQLite integrity checks and showed only the initial routing stage. Coverage and overlapping lines are different from confirmed restrictions on the traveled link. The sample supports a transparent comparison demo with review flags, not a verified commercial route. [Industrial data evidence](DATA_SOURCES.md#authenticated-industrial-run-result)
- **Persistence.** Both archived SQLite files passed `quick_check` and foreign-key checks. The writable QA database passed `integrity_check` and foreign-key checks after browser writes. It held the test shipments, fleet entries, recommendation history, one fuel scenario, and two independent simulator records. Automated tests also check simulation isolation and recommendation restart persistence.
- **Local security.** An unapproved Host got 400, a cross-origin JSON write got 403, and a keyless live-run request got 503. Wrong media type, oversized JSON and malformed JSON got 415, 413 and 422 respectively. A synthetic credential marker was absent from bootstrap, which exposed only availability. The routing client sets a server-side Authorization header and discards bodies containing the key. Git ignore checks passed for `.env`, local SQLite files and key material; a targeted tracked-file signature check returned no matches. This targeted check is not an exhaustive secret scan.
- **Performance.** Eight small local samples had median execution times of roughly 4 ms for saved-run history, 5 ms for loading trip evidence and 82 ms for cached market parsing. These are function timings on the QA fixtures, not network latency or a concurrency benchmark. All 61 Python tests passed in the working environment and the clean install. JavaScript syntax and Git whitespace checks passed.

## Prioritized release plan

1. **Correct release-blocking behavior.** Resolve V1-02 and V1-03 and add browser-level regressions. Fix past-departure presentation at the same time so the keyless demo cannot suggest historical data is actionable.
2. **Make the demo reproducible.** Close V1-01 and V1-08. Prepare a privacy-reviewed keyless demo, verify the package from a clean checkout, and align the version, README and evidence links.
3. **Finish the operational guardrails.** Address layout overflow and slow-run recovery. Run the authenticated road control with a fresh local key if the release will claim live avoidance validation. Otherwise document the scope precisely and keep the review-only behavior.
4. **Run the final acceptance sweep.** Cover desktop, narrow width, keyboard, empty database, keyless demo, provider error and SQLite persistence. Run CI, dependency and credential checks. Tag only after closing the release blockers and explicitly accepting the remaining portfolio limitations.
