# Trip planner architecture

## Phase 3 application

FastAPI and Uvicorn serve a local JSON API and a same-origin browser client. The API reuses `Config` for trip validation and calls the same `pipeline.run` as the CLI. SQLite remains the source of truth for saved inputs, provider evidence, route geometries and processed comparisons. The server reads previous runs without rewriting their assessments and keeps web-generated runs in a separate local database. A single background comparison at a time keeps the local interface responsive and limits concurrent provider use. Route keys and raw response bodies remain outside the browser API.

The frontend uses HTML, CSS and JavaScript modules with Leaflet. This keeps setup to one Python environment and supports accessible controls and geographic layers without a frontend build step. The planner and four analytical views use the same comparison records. The weather view and financial view share a scenario selection and preserve unknown coverage. Cost and exposure estimates remain separate from road and delivery eligibility. [FastAPI static assets](https://fastapi.tiangolo.com/tutorial/static-files/) · [Leaflet map guide](https://leafletjs.com/examples-v1/quick-start/)

Fleet and shipment modules can supply explicit truck, stop and revenue inputs through the same validation contract. Fuel optimization or scenario simulation can propose different inputs while reusing the same forecast assessment, costs and source lineage. Introduce persistent job scheduling or a shared database when concurrent operations justify it.

### Road matching workstream

The matcher now measures the longest contiguous overlap within a tighter buffer and checks road-link geometry independently of the UI. Short proximity to an unused U-turn or road-park link on a straight trace, and brief angular crossings, can be classified as likely off-path. These records remain visible with reasons. Plausibly traveled links with uncertain restrictions still require review. A sustained, closely aligned unconditional prohibition is eligible for exclusion and the existing avoidance search. These rules remain geometric approximations and are separate from posted clearances and permitted-turn verification.

## Implemented corridor pilot

The approved Phase 2 pipeline runs from the CLI and writes a JSON report and SQLite evidence. The original proposal below provides the longer-term design. The pilot code divides responsibilities among configuration validation, provider adapters, analytical functions, and run storage.

- **Routing and roads.** The HGV request sends vehicle dimensions, gross weight, maximum axle load and hazmat status. Five axles are enforced in local configuration. The routing API accepts axle load and does not receive the axle count. Distinct route geometries become candidates. The MTMD WFS requests are bounded to the corridor. Route-to-network overlaps are measured in a local metric approximation. A sustained, closely aligned published transit ban triggers exclusion for a transit shipment. Close matches, conditional rules, warnings with free-text schedules, and incomplete road overlap require review. Exact sign, direction and schedule applicability require dispatcher confirmation. [HeiGIT HGV options](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/routing-options)
- **Weather.** Sample the route at midpoints of pieces up to about 5 km. Allocate provider step travel times by distance within each step, with a labelled average-speed assumption if step timing is unusable. Match the full ETA window for each piece to hourly city forecasts from the nearest usable site within 25 km. A forecast hour represents a pilot matching window of ±30 minutes around its timestamp. Record the site distance, issue time and valid time for inspection. The heuristic flags freezing precipitation, snow, reduced visibility and thunderstorms from forecast condition text. Flagged kilometres count each affected piece once even if several hours flag it. No numeric weather-risk score is computed. Outside available hourly coverage, report a gap.
- **Comparison.** Exclude plausible published transit bans under the pilot overlap rule and group delivery misses and manual-review cases separately. Delivery uses the configured ETA window and flags early arrival as outside the window. Show forecast coverage, total and per-hazard flagged kilometres, and profit side by side. A comparison with complete weather and cost data is marked dominated only if another option in the same constraint group is at least as good on each of those exposure and profit measures and improves at least one. Review-only scenarios still require confirmation.
- **Costs and lineage.** Estimated shipment profit is revenue less fuel, labor, distance-based non-fuel cost and fixed trip costs. Fuel uses the same dated benchmark across the corridor and a configurable consumption rate. The pipeline commits provider attempts and checksummed response bodies to SQLite, and writes candidate and comparison rows together. Missing inputs remain visible in the report. Keep results local while provider redistribution terms remain under review.

## Weather as a shared operational input

All operational modules should use the same location-and-passage-window weather assessment. The reusable classification policy lives in `weather_policy.py`. The report records the policy version and effective configuration, forecast issue and valid times, matched site and distance, forecast lead time, coverage, and evidence for each route piece. Future modules should carry those fields and the source snapshot references forward when they use an assessment. An absent, stale or unclassified forecast remains unknown. A change to departure, route or truck-sensitive policy calls for reassessing exposure before comparing the new scenario.

| Future module | How the decision uses weather |
| --- | --- |
| Shipment scheduling | Assess candidate windows against delivery constraints and forecast severity. Surface coverage gaps and trigger reassessment when new forecasts arrive. |
| Fleet assignment | Compare routes against truck and load constraints first, then apply an explicitly approved vehicle-specific exposure policy. Preserve which vehicle and policy were assessed. |
| Fuel optimization | Compare refuelling stops and detours using their own passage windows so an apparent price saving does not hide a forecast exposure or a data gap. |
| Profitability analysis | Show weather exposure alongside the base margin. Use explicit, reviewable scenarios for weather-driven delay, idling or detours when evidence supports them. Leave unknown inputs visible and preserve the base cost estimate. |

### Advisory severity policy

Pilot defaults are **low** for rain or drizzle, **moderate** for snow or flurries, reduced-visibility labels and explicit windy conditions, **high** for freezing precipitation and thunderstorms, and **severe** for labels indicating heavy rain, heavy snow, or blizzard. Override individual labels' hazard groups with the `weather_severity` object in the trip configuration. The supported levels are `low`, `moderate`, `high` and `severe`. A condition can match multiple groups and the highest configured level determines its band. The policy uses a small set of English condition-text rules and explicit neutral labels. Unrecognized labels are unknown. “Chance of flurries” can trigger the snow rule because it describes possible exposure.

The rules encode dispatch-review assumptions. They have not been calibrated against crash, delay or pavement data. City forecasts cannot resolve local bridge or road-surface conditions, and the pilot does not use quantitative gust thresholds, precipitation rates, vehicle stability models, or alert geometry. A complete assessment with no matched rules is reported as `no_flags` for recognized neutral conditions. Weather assessments are advisory.

The report distinguishes flags at the segment midpoint ETA, flags anywhere in the passage window, and hazards introduced only by widening the segment's unbuffered traversal window. Distances count the full length of each contributing piece. The same piece can contribute to a hazard's buffer-only distance and another hazard's nominal exposure. The severity breakdown counts each flagged piece once at its highest matched severity. For partial coverage the total possible forecast exposure is null. Known flagged pieces are reported separately as a lower bound, alongside unknown distance. Pareto comparisons require complete weather coverage and cost data, and compare cumulative distances at or above each severity threshold alongside total distance, per-hazard exposure and profit. Road exclusions and delivery failures take precedence.

## Road data completeness

Truck-network requests start with padded boxes around roughly 8 km of route geometry. The adapter uses WFS counts where available, splits dense boxes, deduplicates overlapping features, and reconciles each completed tile to the provider count or a terminal page. Requests and response bytes are bounded per layer. If a tile fails, previously retrieved features and their snapshot IDs remain available. The report records a separate layer status and a measured spatial overlap. A missing usable network yields null overlap. A partial network requires review even when its available lines overlap all of a candidate, and a credible restriction in a partial fetch can still exclude a transit route. Road evidence includes street and municipal regulation identifiers when provided. Geometric overlap remains a screening heuristic.

### Restriction-aware route search

The pilot uses configurable pickup and delivery truck entrances in the two corridor areas. Directions requests use a 75 m snapping radius. The planner validates the returned geometry against the entered stops and limits candidates to 150 km. Through traffic is the default. A stop-specific local-service claim needs a cited official rule, a recorded basis, and explicit MTMD segment IDs. An exception is considered only when the record's regulation matches and all its route overlap is within 1 km of that stop along the route. The claim stays in review because the pilot cannot independently establish the job's legal eligibility. A conditional restriction, a same-street restriction outside the stated scope, or a changed rule remains visible and is assessed separately.

After the initial HGV requests, the planner buffers only the MTMD lines that triggered the verified transit-ban screening rule, by approximately 12 m. It sends their union as GeoJSON `options.avoid_polygons` in a new HGV request. It uses a single route per avoidance request and up to three reroutes, accumulating newly found restricted records and stopping on repeat geometry, an unusable mask, or an API failure. If a stop falls inside the avoidance geometry, the report explains that the entrance or its legal access needs to be verified. The search is bounded and the buffers can also suppress nearby legal lanes. [HeiGIT routing options](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/routing-options) · [Hosted limits](https://giscience.github.io/openrouteservice/hosted-api-restrictions)

Every new candidate is screened against fresh road and warning subsets before comparison. A matched restricted or unknown road class requires review unless a specific rule already excludes it. Verified options must pass the checked road and delivery constraints and have complete forecast coverage. Rejected candidates retain their estimated costs and weather evidence for explanation. Routing attempts record the avoidance geometry, restriction record keys, candidate IDs and snapshot IDs. SQLite links candidate geometry to the response that actually returned it.

## Original proposal

**Proposed for owner approval.** Start with a local command-line comparison of route and departure candidates on one Québec corridor. This makes the data and ranking inspectable before adding a dispatcher interface.

```mermaid
flowchart LR
    A[Provider adapters] --> B[Versioned local snapshots]
    B --> C[Validate and normalize]
    C --> D[(SQLite and corridor geometry)]
    D --> E[Match route segments to weather and restrictions]
    F[Truck, departure and shipment inputs] --> E
    E --> G[Compare costs, margin and exposure]
    G --> H[Local comparison table and evidence]
```

## One local pipeline

1. **Ingest.** Build one adapter per provider. Fetch the approved corridor and required fields on demand. Use request timeouts, bounded retries with backoff on transient errors, and rate-limit handling. Use conditional requests when supported. Keep ORS credentials in the process environment and send them in the authorization header. Redact credentials from logs and keep customer identifiers out of provider requests.
2. **Store and normalize.** Keep permitted raw snapshots on disk with source, retrieval time, response checksum and processing status. Store normalized records and comparison runs in SQLite. Keep geometry in GeoJSON and use Shapely and pyproj for a small corridor. Transform to a suitable metric coordinate system for distances and buffers. Use stable IDs where available, deduplicate by provider record and version, and write each validated batch in one transaction so retries are repeatable.
3. **Join and compare.** Generate HGV candidates from public endpoints and the truck specification. Compare route geometry against restriction lines and event points or lines, using route number, direction, effective time and spatial agreement. Nearby parallel roads and ramps need match checks. Mark ambiguous or incomplete coverage for review. Exclude a route from recommendations when a confirmed applicable prohibition overlaps the projected passage window. Show stale and unavailable inputs explicitly.
4. **Return evidence.** Export one summary row per route and departure to CSV, with companion segment evidence in JSON. Include source timestamps, forecast lead time, restriction match status, coverage, cost assumptions and the reasons behind each comparison. Report unknowns separately from checked portions. Adopt PostGIS when corridor size, repeated joins or concurrent use justifies a shared spatial database.

### Data model and provenance

| Record and grain | Key evidence |
| --- | --- |
| Source snapshot per fetch | Source, retrieval timestamp, content hash, licence and schema version |
| Forecast per location or grid cell, model run, variable and valid time/window | Issue time, units, lead time and spatial resolution |
| Road event or restriction per source record and version | Geometry, route identifier, direction, effective interval and vehicle applicability |
| Price per region or station and reporting time | CAD/L, fuel type, posted or surveyed status, date, geography, and sample count for derived aggregates |
| Route segment per candidate and ordered index | Geometry, length, modeled duration and estimated passage window per departure option |
| Comparison per run, candidate and departure | Truck profile, source snapshot references, coverage, assumptions, ranking reasons and metric version |

A reported road condition or posted diesel price is a dated source fact. Forecasts, ETAs, future fuel costs and margins are estimates. Driver-entered rates and shipment revenue are assumptions or business inputs. Use UTC for comparisons and show local times with their Québec corridor time zone. Handle daylight-saving transitions explicitly.

## Match weather to the journey

1. Divide each route into ordered pieces using the routing instructions and geometry. Retain step travel times. For samples inside a step, distribute its duration by distance within that step and label that approximation. Start with roughly 10 km sample spacing and also sample major corridor transitions and alert boundaries. Tune spacing after checking coverage and sensitivity.
2. Add cumulative drive time and explicit stop or break assumptions to each departure time. Store an ETA window around each sample based on a configurable travel-time sensitivity scenario. Recompute all passage times for each departure. The window is a planning assumption.
3. For the pilot, fetch Citypage locations along the corridor and use a nearby forecast point only within a validated service distance. Keep station-to-sample distance and mark gaps. Match UTC ETA windows to the forecast timestamps or verified period boundaries. For the gridded upgrade, select the cell at each sample and the matching lead-time interval. Use interpolation only for continuous fields when justified. Match categorical weather and accumulated precipitation to the provider's native periods.
4. Preserve the model run or issue timestamp for a reproducible comparison. Summarize the expected time or distance exposed to hazards, the main locations, and the fraction with usable weather. Count each piece once per hazard even if its ETA window spans several forecast records. Keep official alert geometry and precise wording where available, and otherwise link to the alert. Treat forecasts of freezing precipitation or gusts as atmospheric signals. Québec 511 road surface reports are a separate observed input.
5. Use hourly Citypage data only within the available window, and coarse period outlooks beyond it when their coverage is verified. For seven-day planning, validate a small GDPS corridor subset at later lead times, then evaluate HRDPS for short-range detail and GEPS for uncertainty. Consider whether the full journey falls within available coverage, including a day-seven departure that arrives later. Time precision should follow the source interval. If two late-horizon departures fall in the same period, report that the data cannot distinguish their weather exposure.

Forecast summaries should explain lead time, spatial resolution, coverage and ETA sensitivity. Start with rules for weather flags and have the owner review their thresholds with dispatcher input before operational use. If ensemble data is added, evaluate member agreement on each hazard and validate against later observations before presenting calibrated probabilities. Weather comparisons are advisory and carry no safety guarantee. Refresh forecasts and official road information near dispatch.

## Economics and recommendations

- Fuel liters = distance in km × truck consumption in L/100 km ÷ 100. Estimated fuel cost uses the benchmark for the assumed purchase location or a documented fleet price. A truck's passage through a region by itself does not imply a purchase there. For a future departure, show price sensitivity using explicit scenarios.
- Operating cost includes driving and relevant waiting time × labor rate, distance × non-fuel variable cost, and known tolls or fixed trip costs supplied for the shipment. Keep the tax basis consistent and avoid double counting fuel and labor. Margin is shipment revenue minus estimated trip cost. Keep revenue, cost rates and units visible.
- Screen confirmed restrictions first. Present eligible candidates with trade-offs in cost, ETA and weather exposure. Use owner-approved preferences to order options and show close comparisons or ties. Flag missing critical inputs so an incomplete trip cannot win on apparently low cost or exposure.

## Verification and Phase 2 approval

Proposed pilot is **Montréal South Shore to Saint-Hyacinthe**, with public coordinates, one owner-specified standard tractor-trailer profile, two candidate routes if the provider returns distinct geometry, and two departures within the observed hourly forecast horizon. If the provider returns a single route, report that result and compare departures. For a second route, test an owner-approved, independently checked HGV waypoint as a separate request. The short corridor is a design recommendation subject to real endpoint and restriction checks.

Pilot sequence and completion criteria:

1. Provision a free HeiGIT key, confirm terms and quota, and validate a real HGV response and candidate geometry. Confirm diesel reuse and the export fields before integration. If reuse remains unclear, accept an explicitly entered, dated fleet price or a manually sourced benchmark with verified permission and keep its provenance.
2. Run the local pipeline with actual provider responses. The output must trace ETA and weather flags to specific segments and times, show road coverage and cost inputs, and explain the largest trade-off for each option.
3. Add offline tests for schemas and repeatable ingestion, ETA and local-time behavior, spatial false matches, stale or absent feeds, restriction overlap, and cost math. Use permitted minimal samples or explicitly labeled test-only fixtures. Keep live smoke checks opt-in and record provider failures independently. Inspect the pilot output against official maps and forecasts before proceeding.

Owner decisions for approval are the corridor and truck profile, the fuel benchmark and cost inputs, and how the comparison should prioritize delivery windows, costs and weather exposure. Evaluate a seven-day release after verifying grid coverage, testing representative winter trips and measuring the added information available for later departures. The pilot demonstrates API integration, repeatable ingestion, geospatial and temporal joins, data quality, and transparent BI metrics with a small operational footprint.
