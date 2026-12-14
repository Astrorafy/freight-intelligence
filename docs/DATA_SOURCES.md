# Data sources and feasibility

Reviewed December 9, 2026. The samples establish accessibility and selected fields for specific responses. Provider documentation supplies the coverage and update claims below. Availability commitments, completeness across the pilot corridor, and historical stability require further validation.

| Source | Access and cost | Coverage and refresh | Reuse and limitations |
| --- | --- | --- | --- |
| **ECCC Citypage Weather** | Public GeoMet OGC API, no key in the probe. Datamart XML is another distribution path. | Canadian forecast locations, including Québec. ECCC describes hourly weather and seven-day local forecasts. Citypage XML is refreshed at least hourly for current conditions and more often when alerts change. Use forecast group timestamps to track issuance. | ECCC Data Services End-use Licence permits royalty-free commercial reuse with attribution. Preserve alert content and intent. Forecast points represent local areas. Hourly precision ends well before day seven. |
| **ECCC gridded forecasts** | Public GeoMet WMS/WCS or Datamart files. Test small numerical subsets before choosing a client and format. | HRDPS covers most of Canada at about 2.5 km, up to four runs daily, to 48 hours. GDPS is global at about 15 km, twice daily, to ten days. Time step and available fields vary by lead time. GEPS supplies probabilistic guidance to 16 days and is a later candidate. | Same ECCC licence. Grid values represent atmospheric forecasts. Verify each hazard field, time window and coverage request. Limit variables, times and geographic extent to control data volume. |
| **Québec 511 / MTMD road events** | Public Données Québec catalogue and geospatial feature service, WFS, with GeoJSON. No key or fee encountered. | Provincial network with uneven municipal coverage. The road warning dataset is listed as real time. Québec 511 says events update as conditions change and that data appears within three minutes of entry on its service. Feed freshness still needs monitoring. | MTMD dataset CC BY 4.0. Warning records may have text descriptions and uncertain end times. A feed snapshot covers published events, and future incidents remain unknown. Add the separate roadworks layer for scheduled records once its timing fields are verified. |
| **MTMD Réseau de camionnage** | Public WFS and bulk files, including GeoJSON and GeoPackage. No key or fee encountered. | Québec-wide road segments, published monthly. | CC BY 4.0. Provides classes and some municipal restrictions, dates and conditions. Check route references and actual applicability, including local delivery exceptions. Québec 511 lists additional load and dimension restrictions. Municipal rules, seasonal limits and unmapped approaches need separate coverage checks. |
| **Régie de l’énergie diesel** | Public station map and XLSX export. The map's gzip GeoJSON asset responded to HEAD. Public read API contract and quotas remain unverified. | Québec stations covered by the reporting program report posted price changes. Verify diesel coverage and price timestamp per station. Regional historical tables contain daily averages and the historical section is updated monthly. | No access fee encountered. Confirm reuse, automated access and republication terms before committing snapshots or deploying an adapter. Use a dated regional posted average or a station-derived benchmark with sample counts once terms are verified. Posted price includes taxes and can differ from fleet purchase price. |
| **HeiGIT openrouteservice** | Hosted Directions requires a key. Free Standard plan reported at 2,000 Directions/day and 40/minute. Verify the actual account quota and terms when provisioning. | OpenStreetMap-based routing with Québec expected within coverage. Verify HGV output for the pilot corridor. Hosted alternatives limited to 100 km and up to three. Avoid-area requests are limited to 150 km and have polygon limits. No guaranteed Québec graph refresh interval was verified. | HeiGIT staff identify hosted results as CC BY-SA 4.0. Confirm current attribution, caching and redistribution terms and preserve OSM credit. HGV restrictions depend on mapped attributes. Confirm actual dimensions and access conditions independently. |

### Provider references

- ECCC [GeoMet API](https://api.weather.gc.ca/openapi?f=html), [weather forecasts](https://weather.gc.ca/mainmenu/weather_menu_e.html), [update FAQ](https://eccc-msc.github.io/open-data/faq/readme_en/), and [data licence](https://eccc-msc.github.io/open-data/licence/readme_en/).
- ECCC [HRDPS](https://eccc-msc.github.io/open-data/msc-data/nwp_hrdps/readme_hrdps_en/), [GDPS](https://eccc-msc.github.io/open-data/msc-data/nwp_gdps/readme_gdps_en/), [GDPS subset guidance](https://eccc-msc.github.io/open-data/msc-data/nwp_gdps/readme_gdps-geomet_en/), and [GEPS](https://eccc-msc.github.io/open-data/msc-data/nwp_geps/readme_geps_en/).
- Québec [511 FAQ](https://www.quebec511.info/fr/quebec511/faq.asp), [Avertissement routier](https://www.donneesquebec.ca/recherche/dataset/avertissement-routier), [Travaux routiers](https://www.donneesquebec.ca/recherche/dataset/travaux-routiers), [Réseau de camionnage](https://www.donneesquebec.ca/recherche/dataset/reseau-camionnage), and [load and dimension restrictions](https://www.quebec511.info/fr/diffusion/etatreseau/default.aspx?type=2).
- Régie [public station prices](https://regieessencequebec.ca/), [consumer FAQ](https://www.regie-energie.qc.ca/fr/foire-aux-questions/prix-essence-quebec/pour-les-consommateurs), and [historical pricing](https://www.regie-energie.qc.ca/fr/consommateurs/informations-pratiques/prix-des-produits-petroliers).
- HeiGIT [current API hostname](https://ask.openrouteservice.org/t/url-api-openrouteservice-org-removed/8189), [Directions constraints](https://giscience.github.io/openrouteservice/hosted-api-restrictions), [plan](https://account.heigit.org/info/plans), [terms](https://account.heigit.org/info/tos), and [staff clarification](https://ask.openrouteservice.org/t/free-plan-in-an-app-with-a-paid-tier-license-cc-by-sa-4-0-personal-data-and-attribution-questions/8079/).

## Live probe log

| Request | Result and evidence |
| --- | --- |
| GET `https://api.weather.gc.ca/collections/citypageweather-realtime/items?f=json&limit=1&bbox=-74,45,-73,46` | **200**. One point at Saint-Rémi (−73.8°, 45.25°). It included `currentConditions`, `warnings`, 24 `hourlyForecastGroup.hourlyForecasts` entries and 13 `forecastGroup.forecasts` periods. Hourly fields included timestamp, condition, temperature and wind. The sample validates structure, with no corridor representativeness claim. |
| GET `https://www.donneesquebec.ca/recherche/api/3/action/package_show?id=avertissement-routier` and repeat with `id=reseau-camionnage` | **200** each. Both catalogue responses supplied the CC BY 4.0 licence and distribution URLs. Catalogue responses describe datasets. |
| GET `https://ws.mapserver.transports.gouv.qc.ca/swtq?service=WFS&version=2.0.0&request=GetFeature&count=1&srsname=EPSG:4326&outputformat=geojson&typeNames=ms:evenements` and repeat with `typeNames=ms:aq_camion` | **200** each. Each GeoJSON response contained one LineString. Warning fields included `numeroRoute`, `direction`, `duree` and `enVigueurDepuis`. Truck fields included `idrte`, `descclasse`, `reglmun` and `cdlongueur`. An initial PowerShell parse failed because the response body was a byte array. UTF-8 decoding resolved it. |
| GET `https://regieessencequebec.ca/` and HEAD `https://regieessencequebec.ca/stations.geojson.gz` | **200** each. The asset reported `application/geo+json`, gzip encoding, ETag, Last-Modified and a 60-second cache directive. These headers describe delivery. Publication cadence, diesel columns, timestamp meaning and missingness remain untested. The linked XLSX is the documented export. |
| GET `https://api.heigit.org/openrouteservice/v2/directions/driving-hgv/geojson` without credentials | **401**. Host reachable and access rejected. Phase 2 must send an authenticated POST with a real HGV profile and check geometry, instructions, alternatives, and restrictions. The legacy host was included in initial connectivity checks before the retirement notice was confirmed. |

The restricted shell returned DNS failures and the web reader could access reference pages but could not open the raw weather/catalogue URLs. The successful probes above used network-authorized read-only shell requests. No bulk dataset or provider payload was stored. HRDPS, GDPS, GEPS, and additional road layers were reviewed from documentation only.

## Phase 2 corridor checks

On December 9, 2026, a pilot run stored HTTP 200 responses from the three public providers in the local SQLite database. Before an authenticated route exists, collection uses the bounding box of the Boucherville and Saint-Hyacinthe pilot coordinates with a buffer. With a route it uses the returned geometry extent.

| Source | Pilot run result |
| --- | --- |
| ECCC | 30 Citypage forecast points returned. The live hourly schema uses a group issue timestamp and per-entry valid timestamps, with bilingual condition labels. The adapter validates both timestamps and surfaces missing or stale coverage. |
| MTMD warnings | Zero results inside the initial narrow bounding box. The result is a snapshot of that query area. |
| MTMD trucking network | 3,432 features in seven pages. Adding `sortBy=objectid` caused HTTP 403. The working adapter uses `count` and `startIndex`, rejects duplicates, and treats page-limit or count discrepancies as incomplete. |
| Régie diesel | The official regional daily CSV returned 34,492 bytes. The latest nonempty Montérégie daily entry as of the run was November 30, 2026 at 254.4 cents/L. The adapter validates the units and chooses a dated observation at most ten calendar days old. |
| HeiGIT routing | No `ORS_API_KEY` was configured. The run emitted zero route comparisons and recorded the credential gap. The authenticated HGV POST and alternative-route return shape still require a live test. |

The Régie provides an official annual CSV download for regional daily averages. The adapter fetches this small report per run and converts cents/L to CAD/L. It uses Montérégie for this corridor, records the exact file URL, observation date and age, and labels a configured fallback separately. Keep the SQLite database local while republication terms remain unverified. [Régie downloadable regional series](https://www.regie-energie.qc.ca/fr/consommateurs/informations-pratiques/carburant-diesel-par-region-administrative-du-quebec-version-telechargeable)

## First authenticated corridor validation

On December 9, 2026, the live HGV request returned HTTP 200 with two distinct route geometries. SQLite stored both candidates and all four route and departure combinations. The four processed evidence records matched the JSON report exactly. Snapshot checksums, SQLite integrity and foreign keys passed. This review used the local database in read-only mode and did not read the API key.

| Route | Departure (EST) | Forecast-flagged distance | Estimated profit | Road status |
| --- | --- | ---: | ---: | --- |
| 1 | 08:40 | 38.15 km | CAD 279.62 | Review |
| 2 | 08:40 | 39.76 km | CAD 283.47 | Review |
| 1 | 10:40 | 0.00 km | CAD 279.62 | Review |
| 2 | 10:40 | 0.00 km | CAD 283.47 | Review |

All four modeled arrival windows fit the configured delivery window. Route 2 used provider step timings, took an estimated 46 minutes 34 seconds and was 44.73 km long. On both departures the estimated fuel cost was CAD 39.83, based on the published Montérégie benchmark of CAD 2.544/L dated November 30. The later departure was nondominated within the manual-review group.

### Weather evidence

Replaying the calculation from the saved HGV and ECCC snapshots reproduced both Route 2 exposure values with full coverage under the pilot's hourly matching rule. The ECCC site forecasts were issued at 05:00 EST. For the 08:40 departure, the 09:00 records forecast *Flurries* at Sainte-Julie, Otterburn Park and Saint-Hyacinthe, and *Cloudy* at Longueuil. Those flurries overlapped the passage windows of eight of nine route pieces. The model counted the full length of each flagged piece once, yielding 39.76 km. The last three pieces also touched 10:00 *Cloudy* records, so their full lengths represent potential exposure under the 15-minute ETA buffer.

For the 10:40 departure, the matched 11:00 records were *Cloudy* at all four sites, and the applicable 12:00 records at Saint-Hyacinthe were *A mix of sun and cloud*. None triggered the pilot's hazard rules. These values describe forecast exposure under the matching rule. Québec road surface and actual weather conditions were outside this check.

### Road-network pagination

The authenticated run requested the combined route bounding box with padding (`-73.479711,45.561579,-72.957848,45.646483`, CRS84). The trucking WFS returned ten full HTTP 200 pages of 500 features, all with distinct object IDs. The application reached its own ten-page guard at offset 4500. A follow-up WFS `resultType=hits` request on the same bounds reported 7,310 matches, and a one-feature request at offset 5000 returned HTTP 200. The positive test beyond the guard shows that the cap was application-side. The live count is a follow-up measurement and may change with the provider dataset.

The pipeline saved all 5,000 raw features but discarded them from the analytical inputs when the adapter raised its limit error. Consequently, the reported 0% network overlap measures a missing analytical input. The separate road-warning query returned one A-25 record and neither candidate matched it. The road status remains review for all four comparisons.

### Proposed corrections before interface work

1. Query the trucking network in smaller boxes around the actual route geometry. Preflight each box with WFS `resultType=hits`, split large boxes, and retain per-run request and byte limits. Deduplicate overlapping boxes by source feature ID. Require a terminal page or reconciliation with an available count. Test full final pages, duplicate pages, partial tile failure and the current corridor size.
2. Track road-source completeness independently from measured route overlap. Preserve snapshot IDs and counts for partial fetches. Surface any verified applicable restriction from the available features while unverified portions stay in review. Show unknown overlap when no usable network records reached analysis.
3. Label the existing metric “kilometres with possible forecast exposure.” Distinguish flags present at nominal passage time from flags introduced by the ETA buffer, and expose both with forecast site and lead time. Add a regression test for a window that straddles a flurries-to-cloudy boundary.

Re-run both departures after the pagination correction, reconcile the fetched road records, and spot-check restriction matches against official maps before using this comparison as an interface acceptance example.

## Post-correction validation

The revised weather assessment replayed the archived routing and forecasts. Route 2 retained 39.76 km of possible exposure at 08:40, all moderate snow under the default policy, and 0.00 km at 10:40. All 39.76 km also flagged at the nominal sample ETAs, so the ETA buffer alone added no flagged distance in this saved case. The offline suite separately exercises a forecast boundary at which the buffer adds a hazard.

A credential-free MTMD check against the saved route geometries returned 3,157 unique trucking features, 12 completed tiles, 29 logical requests and no invalid geometries or page issues. The matcher measured 100% geometric network overlap for both saved routes. It flagged 16 Route 1 and 23 Route 2 transit-ban segment records for the saved non-local-delivery assumption. The strongest matches are on Boucherville streets named in the routing instructions, including Rue Nicolas-Manny and Rue Le Baron, with the records referencing municipal regulation 2015-156-3. These are segment counts, so several records can refer to the same street. Under the current rule both saved routes are excluded for transit. Posted signs and the actual pickup's eligibility for local delivery still need confirmation. The earlier nondominated result was based on an incomplete road analysis.

This check reused the authenticated route snapshot. It made no new HeiGIT request and did not read or use an API key. The next authenticated run should use fresh departures and write to a separate database and report directory as described in the README.

## Restriction-aware avoidance investigation

HeiGIT documents polygon and multipolygon avoidance for Directions. The public Directions options describe geographic masks and do not document an input that takes arbitrary MTMD segment IDs directly. The hosted limits list 150 km for requests with avoid areas, 200 km² of avoid-polygon area, and 20 km of polygon extent. The pilot sends buffered MTMD geometry, keeps the HGV profile and rechecks any returned route against official data. [HeiGIT routing options](https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/routing-options) · [Hosted API limits](https://giscience.github.io/openrouteservice/hosted-api-restrictions)

On December 9, 2026, a replay of the two archived HGV candidates against fresh public MTMD data reproduced the 16 and 23 candidate-level exclusions and generated an avoidance mask from 36 distinct records. The replay stopped before the credentialed request. Automated tests cover the avoidance POST payload, a returned alternative, separate road snapshots, a blocked stop, and scope of local-service evidence. The next authenticated validation must confirm whether hosted HGV routing accepts the actual mask and returns a distinct candidate. [MTMD trucking network](https://www.donneesquebec.ca/recherche/dataset/reseau-camionnage)

### Industrial validation locations

Public address geocoding returned point-address matches for the facilities below. The pilot coordinates are nearby public road centerline points computed from MTMD WFS line geometry. This keeps the test on the named truck-transit road rather than targeting an unverified private gate. Both stops use `through` mode. The endpoint check establishes the class of the selected public road segment. Adjacent lanes, permitted turns and the full route will be assessed on the authenticated run.

| Stop | Facility and public-road coordinate (longitude, latitude) | MTMD evidence |
| --- | --- | --- |
| Boucherville pickup | Premier Bulk Systems truck access, 31 rue de Montgolfier. `[-73.4279832, 45.5538582]` | Rue De Montgolfier, `Transit (permis)`, segment `631268bf12694fed8af132681eca2063`, 33 m from the geocoded address point. The operator explicitly lists this address for trucks. |
| Saint-Hyacinthe delivery | Commercial truck facility frontage, 3630 boulevard Laframboise. `[-72.9788657, 45.6452753]` | Boulevard Laframboise (Route 137), `Transit (permis)`, segment `3a1e28ae82d6415ca32023c014c731e5`, 26 m from the address point. Nearby Avenue Allaire is unclassified, so the pilot point is explicitly on the Laframboise segment. |

Sources are the [Premier Bulk truck-access listing](https://www.premierbulk.com/about/locations1/boucherville-contact-details), [Saint-Hyacinthe truck facility listing](https://www.canpages.ca/business/QC/saint-hyacinthe/trucks-retail/5026-887200.html), [ArcGIS public address geocoder](https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer), and [MTMD trucking network](https://www.donneesquebec.ca/recherche/dataset/reseau-camionnage). Neither facility’s private gate location or authorization to enter was checked.

If the industrial pair produces no initial restriction conflict, it validates the normal HGV path but does not exercise avoidance. Run the historical demonstration endpoints as a separate through-traffic control and inspect the next `routing_attempts` entry for an authenticated `avoid_restrictions` result. Successful avoidance requires a distinct returned geometry and a subsequent MTMD screening result, not just HTTP 200.

### Authenticated industrial run result

The December 9, 2026 run at 07:09 EST returned two HGV candidates in one HTTP 200 routing response. Both candidates shared the same A-20 instruction and had the same 12 road review records. The four JSON comparisons matched SQLite, snapshot body hashes matched, and SQLite integrity and foreign-key checks passed. All arrival windows met the configured delivery requirement. Forecast coverage and modeled geometric overlap each reported 100%. MTMD collection completed ten trucking tiles with 1,820 unique records and no invalid geometries. The warning query returned zero records. There was no pagination failure.

| MTMD class | Records per candidate | Audit of the saved geometry |
| --- | ---: | --- |
| Interdit en tout temps | 2 | Actual prohibitions on two Beloeil links marked as unauthorized U-turns (object IDs 122087 and 124820). The A-20 trace passed beside them. Loose overlap was 29.7 m and 28.1 m, falling to 14.5 m and 12.9 m with a 4 m buffer. The provider instructions show continued A-20 travel and no U-turn in this section. The links likely triggered proximity false positives. |
| Restreint | 7 | Five motorway ramps and two intersecting roads, Grand Rang and Route 227. MTMD allows heavy traffic on this class and notes that specific conditions can apply. The saved records did not identify an applicable truck-specific prohibition. Buffer overlap around ramp merges or crossings can make nearby features look traversed. |
| Non classifié | 3 | One unauthorized U-turn link and two road-park records. These were near the shared A-20 trace. The unclassified records leave applicability unresolved where the route actually uses such a link. |

The report's broad geometric coverage metric measures overlap with available MTMD lines. It does not establish that each flagged feature is on the driven path. No match had the planner's `excluded` classification, so the only routing attempt was `initial`. The live run did not test an authenticated avoidance request. The restriction classifier also handles unconditional prohibitions as review today. A confirmed traversal of one should produce an exclusion and be eligible for rerouting.

Before presenting a route as verified or suitable for dispatch, improve road matching to distinguish traveled links from neighboring, merging or crossing links. Validate against this saved industrial case and a true-ban control. Exercise an authenticated avoidance request on the control and check its returned route with fresh MTMD data. A comparison-only interface can show candidate costs and weather now if it separates confirmed restrictions, ambiguous matches, unknown coverage and an empty verified list. It should distinguish an option that is nondominated within the review group from a verified option.

The Phase 3 matcher replayed the saved industrial geometry against its stored MTMD records. Per route, six flags moved to likely off-path, including both unauthorized Beloeil U-turn links. Six matches still require review and neither route is verified. Saved run history retains the original analytical result.


## Phase 6 extended forecast validation

ECCC's public MSC GeoMet WMS serves the Global Deterministic Prediction System (GDPS) 15 km product. Datamart publishes its run files twice daily. The adapter checks the date, model cycle and presence of the exact 168-hour temperature file name before requesting numeric point evidence from GeoMet. Each request selects one layer, with explicit valid and reference timestamps. No ECCC credentials or paid service are required. ECCC's licence and attribution apply. [GDPS product](https://eccc-msc.github.io/open-data/msc-data/nwp_gdps/readme_gdps_en/) · [Datamart schema](https://eccc-msc.github.io/open-data/msc-data/nwp_gdps/readme_gdps-datamart_en/) · [GeoMet WMS](https://eccc-msc.github.io/open-data/msc-geomet/wms_en/) · [Licence](https://eccc-msc.github.io/open-data/licence/readme_en/)

The live adapter retrieved a GeoJSON forecast at −73.20°, 45.60° from the 2026-12-10 12:00 UTC model run, valid 2026-12-17 12:00 UTC (+168 h). It validated a temperature of −9.87 °C, six-hour precipitation of 0 mm and gust of 3.28 km/h. The Datamart directory confirmed the matching +168 h file without downloading the GRIB file. The test produced an empty or unmatched optional-layer response and a network failure. A separate probe returned an empty snowfall response. Missing responses remain null. A combined multi-layer point request failed with `InvalidLayersParameter`; the adapter uses single-layer requests. An extended Citypage sample exposed named periods without verified absolute boundaries for matching, so longer-range passage matching uses GDPS timestamps.

| Indicator | Interpretation |
| --- | --- |
| Temperature | Model air temperature at the valid time. Does not describe pavement temperature or prove icing. |
| Precipitation | Model accumulation over the six hours ending at the valid time. When phase is missing, nonzero accumulation flags precipitation with unknown phase. |
| Snowfall and freezing rain | Snow water equivalent and categorical precipitation type where individual responses validate. Snow water equivalent is a liquid depth, separate from snow depth. No claim of complete corridor coverage for either layer. |
| Wind gust | Verified numeric GeoMet value converted from m/s to km/h. The pilot flags 60 km/h and above under the configured wind severity. This is an advisory threshold. |
| Visibility | Hourly text may flag fog or blowing snow. No validated numeric visibility layer is used. |

The corridor replay used two archived HeiGIT geometries with current public weather and a new comparison. Both near-term scenarios had 100% classified Citypage coverage. The first pass had no complete GDPS samples because each sampled cell lacked at least one core field. A bounded retry reused seven cached responses and reached 62.5% classified GDPS coverage on each route for both December 17 departure samples. Provider gaps kept total exposure unknown. Both departure samples used the same native model window, and road checks were intentionally unavailable in this replay, so it produced no favorable or verified option. SQLite foreign-key checks passed.

Local evidence is under `data/phase6-validation-20261210-192859/`: `pilot.sqlite` and `reports/comparison-0fad8895212e4ba9a41f3a0192795536.json`. The replay used no routing key.


## Phase 8 fuel data validation

On December 10, 2026 the public 2025 and 2026 Régie regional CSVs returned HTTP 200. The application validated both files and found observations for 17 Québec regions. Montérégie’s latest observation in the 2026 response was **November 30, 2026 at 2.544 CAD/L**. The application keeps the observation date separate from retrieval time. A daily series may contain gaps, and monthly trends use only published observations. [Regional downloadable statistics](https://www.regie-energie.qc.ca/fr/consommateurs/informations-pratiques/carburant-diesel-par-region-administrative-du-quebec-version-telechargeable)

The official public station map loaded a compressed GeoJSON publication with 2,487 features and a generated timestamp. The application retained 75 points in the pilot rectangle and found 35 within 3 km of the first archived HGV route. Of those, 32 included a usable posted diesel price. Every candidate remained **truck access unverified**. The station record provided location, operating status, and available fuel and prices. It did not provide truck access or a separate diesel-price timestamp for each station. The app links the price to the snapshot publication time. The map can omit commercial cardlock facilities. [Official station map](https://regieessencequebec.ca/) · [Régie consumer FAQ](https://www.regie-energie.qc.ca/fr/foire-aux-questions/prix-essence-quebec/pour-les-consommateurs)

An OpenStreetMap service probe timed out and alternate mirrors returned unusable or rejected responses. The application uses the Régie source for the pilot. The Régie provides public access and a download option. Its FAQ describes open-data publication as under consideration. The project keeps cached provider files local and cites the source. No routing key was used for validation. See `data/phase8-public-validation/validation.json` and its SQLite cache.


## Keyless demo evidence

The packaged `src/freight_intelligence/demo_data/pilot-archive.json` is a minimized presentation excerpt from the December 10, 2026 replay `0fad8895212e4ba9a41f3a0192795536`. The underlying HGV geometry was captured December 9 on the published Boucherville–Saint-Hyacinthe pilot endpoints. The excerpt keeps two routes and two departure times per route with the original forecast issue and valid times. It removes raw provider responses, road-source records and price feeds. Fictional company prices and operating costs are applied locally to the recorded geometry and durations. The replay's road status remains review-only. [Replay validation](#phase-6-extended-forecast-validation)

- Routing excerpt © openrouteservice by HeiGIT. Map data © OpenStreetMap contributors. The hosted routing excerpt is distributed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) per [HeiGIT's hosted terms](https://account.heigit.org/info/tos) and [provider licensing clarification](https://ask.openrouteservice.org/t/free-plan-in-an-app-with-a-paid-tier-license-cc-by-sa-4-0-personal-data-and-attribution-questions/8079/). [OpenStreetMap attribution](https://www.openstreetmap.org/copyright)
- Weather data source is Environment and Climate Change Canada, Meteorological Service of Canada, via MSC GeoMet. Contains information licensed under the Environment and Climate Change Canada Data Services End-use Licence. Forecast values are archived, and displayed classifications reflect the application policy. [ECCC licence](https://eccc-msc.github.io/open-data/licence/readme_en/)
