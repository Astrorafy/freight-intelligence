# Freight Intelligence

Freight Intelligence is a local web application for comparing freight routes and departure times on the **Boucherville–Saint-Hyacinthe** pilot corridor in Québec. It brings together truck routing, weather forecasts, road restrictions and shipment economics so a dispatcher can see why a candidate is excluded, requires review or passes the pilot checks.

## What it does

- **Trip Planner** — Configure truck entrances, a five-axle vehicle, two or more departure times, a delivery window, and shipment and operating costs. Compare route maps, estimated arrivals, forecast exposure and estimated profit.
- **Road Intelligence** — Screen routes against Québec trucking-network records and road warnings. Inspect ambiguous matches and source coverage separately. Automatic restriction-aware rerouting is experimental.
- **Weather Intelligence** — Match Environment and Climate Change Canada forecasts to expected passage windows. Compare local hourly Citypage forecasts and extended GDPS guidance. Inspect passage timelines, severity, coverage, freshness and favorable tested departures.
- **Financial Analytics** — Trace estimated profit to fuel, labor, distance costs and fixed costs. Use company diesel prices by default, with a dated benchmark or explicitly labeled assumption available by choice.
- **Overview and run history** — Reopen saved comparisons and trace their estimates to stored provider snapshots. A run with no qualifying candidate shows **No verified option**.
- **Fuel Intelligence** — Record company fuel inputs, screen potential stops, compare reserve and delivery checks, and estimate net savings after detour costs.
- **Shipments** — Create, edit, duplicate and cancel shipments. Use the searchable table and pickup calendar, then open a shipment directly in the Trip Planner. Overview highlights upcoming work, overdue shipments and forecast or verification gaps.
- **Fleet** — Manage vehicles, maintenance and odometer records. Assign units to shipments and inspect forecast suitability, scheduled utilization and estimated profitability.

## Start the local web app

Requires Python 3.11 or newer. From the project directory in PowerShell, use the Windows Python launcher. If `py` is unavailable, use the full path to your installed Python executable.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[web]'
.\.venv\Scripts\python.exe -m freight_intelligence.web
```

Open [Freight Intelligence](http://127.0.0.1:8000). On Linux or macOS, run `python3 -m venv .venv` and use `.venv/bin/python` in place of the PowerShell path. Use `--port` to select a different port and `--data` to select a local data directory.

Saved runs under `data/` can be viewed without a key. A fresh clone starts with an empty run history. To run a live comparison, create a free Standard key in your [HeiGIT account](https://account.heigit.org/info/plans), stop the server, and relaunch it with this masked prompt:

```powershell
$secureKey = Read-Host 'HeiGIT API key' -AsSecureString
try {
    $env:ORS_API_KEY = [System.Net.NetworkCredential]::new('', $secureKey).Password
    .\.venv\Scripts\python.exe -m freight_intelligence.web
} finally {
    Remove-Item Env:ORS_API_KEY -ErrorAction SilentlyContinue
    $secureKey.Dispose()
}
```

Open **Configure trip**, review the example truck assumptions and costs, and select **Run comparison**. The server listens on loopback and sends the key to HeiGIT from the Python process. The browser receives comparison data and routing availability. New web runs are stored in `data/web.sqlite` and `data/web-reports/`. Keep those records and credentials local.


## Try the keyless portfolio demo

After installation, initialize a new demo directory and launch the site using it. An existing directory is rejected to protect your records.

```powershell
Remove-Item Env:ORS_API_KEY -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m freight_intelligence.demo --data data/demo
.\.venv\Scripts\python.exe -m freight_intelligence.web --data data/demo
```

Open [Freight Intelligence](http://127.0.0.1:8000). The Trip Planner loads two historical truck routes and four saved comparisons. Switch to **Weather Intelligence** to compare hourly and day-seven evidence. **Road Intelligence** shows **No verified option** because road screening was unavailable in the archived replay. **Shipments**, **Fleet**, and **Overview** contain fictional company records scheduled relative to setup time. Use **Compare a refuelling stop** or **Simulate this trip** from the Planner to try a keyless workflow.

Demo creation makes no provider requests. The map may request optional OpenStreetMap background tiles. Routing geometry and forecast values are dated excerpts from the December 10, 2026 public-provider replay. Company prices, operating costs and shipment records are fictional. The demo excludes raw provider responses, station exports, credentials and private operational records. [Archive provenance and licences](docs/DATA_SOURCES.md#keyless-demo-evidence)

## Architecture

| Layer | Implementation |
| --- | --- |
| Application | FastAPI and Uvicorn serve a local API and a same-origin frontend built with HTML, CSS and JavaScript. |
| Map | Leaflet renders candidate geometry and forecast samples. OpenStreetMap provides optional background tiles. |
| Analytical engine | Python and Shapely validate the truck profile, compare route geometry with road records, estimate passage times, classify weather exposure, and calculate trip costs. |
| Evidence | SQLite stores runs, source snapshots, route candidates and comparison records. JSON reports expose analytical details and source gaps. |

The web app and CLI use the same engine. Road and delivery constraints take precedence, then comparisons preserve trade-offs between weather exposure and profit. Weather assessment is a shared input designed for future scheduling, fleet assignment, refuelling and scenario analysis. [Architecture](docs/ARCHITECTURE.md) · [Data sources and live validation](docs/DATA_SOURCES.md) · [OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/)

## Manage shipments

Open **Shipments → New shipment**. Enter the customer, pickup and delivery labels and truck-entrance coordinates, cargo weight, shipment revenue and Québec-local pickup and deadline times. Search by reference, customer, place, status or pickup date (`YYYY-MM-DD`). The calendar displays scheduled pickups.

Assign **Draft**, **Planned**, **In Transit**, **Delivered** or **Cancelled** through the shipment workflow. These are manual dispatch statuses. GPS tracking is unavailable. Delivered and cancelled records stay in history and can be duplicated as new drafts. Duplicating a shipment leaves behind its previous analysis and any local-service exemption claim.

For a draft or planned shipment, select **Analyze in Trip Planner** and review the departure options, loaded gross vehicle weight and operating costs. The planner takes the stops, cargo constraint, revenue and deadline from the shipment. A completed run adds its forecast exposure, cost, profit and road verification to the shipment. Changes to planning inputs clear that association until a new run finishes. Editing a shipment or browsing saved analysis works without a HeiGIT key. New live comparisons require the local server key described above.

Shipment records and customer information are stored locally in `data/web.sqlite`. Forecasts are advisory, saved analyses show their run time, and missing forecasts and unverified routes remain explicitly marked. [Shipment architecture](docs/ARCHITECTURE.md#phase-4-shipment-management)

## Manage the fleet

Open **Fleet → New vehicle** to record the truck, axle layout, weight and payload limits, fuel assumptions, and operating and maintenance rates. Select a vehicle to edit it, duplicate its specifications, archive it, schedule maintenance or enter an odometer reading. Copies get a new unit identifier and fresh records. Record observed odometer readings separately from manual estimates. Availability and maintenance completion are manual.

In **Shipments**, open a draft or planned shipment and select **Save assignment**. A planned or in-transit shipment reserves its vehicle from scheduled pickup through the delivery deadline. The app checks payload, overlapping reservations, maintenance windows and availability. Draft assignments do not reserve the vehicle. When analyzing the shipment, the planner uses the saved specifications, estimated gross weight (tare plus cargo), and cost rates. You can also choose **Use in Trip Planner** from a vehicle and enter a standalone cargo weight. The live pilot supports five-axle diesel configurations on the Boucherville–Saint-Hyacinthe corridor. Compare the estimated loaded weight and axle limits with the actual vehicle before dispatch.

Fleet and Financial Analytics show reserved hours over the next seven days and estimated profit from the latest linked scenario per assigned shipment with a usable estimate. Road Intelligence shows the recorded vehicle limits and any manual weight notes. Fleet weather suitability uses the existing forecast assessment and the recorded winter-equipment declaration. Missing or past forecasts remain **Unknown**. Forecast screening is advisory and independent of road clearance. Fleet records, assignments and saved evidence can be browsed without a routing key. [Fleet architecture](docs/ARCHITECTURE.md#phase-5-fleet-management)


## Plan across seven days

In **Trip Planner**, add departure times from the next seven days and check that the delivery window makes sense for each option. Open **Weather Intelligence** to compare route timelines and look for favorable tested departures. In **Shipments**, open **Weather timeline** on a linked analysis to see its saved scenario. Fleet and Financial Analytics use the same forecast evidence. Refresh by running a new comparison when the saved forecast is outdated. Historical reports stay available. [Forecast design](docs/ARCHITECTURE.md#phase-6-seven-day-predictive-planning)

## Pilot limits

- The application accepts pickup and delivery coordinates in the two pilot areas. Through traffic is the default. A local-service claim requires stop-specific evidence and remains subject to review.
- Road matching is geometric. Nearby ramps, intersections and parallel roads can produce ambiguous matches. Published restrictions, posted signs and conditions at dispatch still need review. The authenticated HGV baseline succeeded. HeiGIT accepted an explicit avoidance polygon and returned the same already-avoiding route. A confirmed on-route prohibition triggering a distinct automatic reroute has yet to be demonstrated. The same verification checks apply to every returned candidate. [Routing validation](docs/RELEASE_QA.md#phase-103-live-routing-validation)
- Seven-day planning compares 2–10 departures. Hourly Citypage forecasts take precedence when available. Longer-range GDPS guidance uses approximately 15 km grid cells and six-hour windows. Missing fields, incomplete passage coverage and outdated forecasts are explicitly marked. Forecast flags are advisory.
- Financial results use a company-entered diesel price first. Without one, select the optional published benchmark or provide a labeled cost assumption. Fuel expense and profit stay unknown when no price is usable.

## CLI and tests

The CLI can use the base installation with `pip install -e .`. Generate a fresh local configuration from the [example](config/pilot.example.json):

```powershell
New-Item -ItemType Directory -Force data | Out-Null
$config = Get-Content config/pilot.example.json -Raw | ConvertFrom-Json
$first = [DateTimeOffset]::UtcNow.AddHours(2)
$config.departures = @($first.ToString('o'), $first.AddHours(2).ToString('o'))
$config.delivery_window = @($first.ToString('o'), $first.AddHours(5).ToString('o'))
$configPath = 'data/pilot-' + [DateTimeOffset]::UtcNow.ToString('yyyyMMdd-HHmmss') + '.json'
$config | ConvertTo-Json -Depth 8 | Set-Content $configPath -Encoding UTF8
```

Review the example assumptions and replace the stop coordinates with the truck entrances for the job. Run the comparison by substituting the following command for the web launch inside the masked-key block:

```powershell
.\.venv\Scripts\python.exe -m freight_intelligence compare --config $configPath
```

For a local-service claim, use `access: local_service` on the applicable stop and include an `evidence` object with `official_source`, `regulation`, `basis` and `segment_ids`. See [restriction-aware route search](docs/ARCHITECTURE.md#restriction-aware-route-search).

Run the offline test suite with:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Next authenticated validation

Use fresh departure times and a separate database and report directory. The industrial endpoints validate normal HGV routing. Use the historical demonstration endpoints as a through-traffic control if the industrial route has no initial restriction conflict.

```powershell
.\.venv\Scripts\python.exe -m freight_intelligence compare --config $configPath --db data/validation-03.sqlite --output data/validation-03
```

Inspect `routing_attempts` for the avoidance response, the road-source coverage and the screening outcome for each distinct candidate. Check `verified_options` before interpreting weather or financial trade-offs. [Industrial validation evidence](docs/DATA_SOURCES.md#authenticated-industrial-run-result)


## Proactive Intelligence

Open **Overview → Recommendations** to review upcoming shipments, fleet conflicts, forecast gaps, road verification, estimated losses and evidence-backed alternative departures or routes. Expand a recommendation to see its evidence, expected business impact, uncertainty and links to the affected records. Acknowledge it to keep it visible, or dismiss or resolve it to move it to History.

The local server assesses stored shipment, fleet and trip evidence every minute while it runs. **Reassess** checks that evidence on demand. A refresh alert points to the shipment or saved analysis so dispatchers can request a new live comparison when needed. Trip analysis and updates to assignments or departures remain deliberate dispatcher actions. [Recommendation rules and limitations](docs/ARCHITECTURE.md#phase-7-proactive-intelligence)


## Fuel Intelligence

1. In **Fleet**, set the recorded tank capacity. Open **Fuel inputs** for the diesel unit and save its company price and source, consumption rate, current litres, reading time and reserve. Trip Planner uses these company prices and consumption rates for newly analyzed assigned trips.
2. In **Trip Planner** or **Shipments**, open a saved scenario and select **Fuel planning** or **Compare a refuelling stop**. Enter your actual station or company quote, detour legs, extra driving and stop time, and any fees. You can also compare the same route with manual fuel inputs.
3. Use **Refresh public data** to see optional regional benchmarks, historical trends and candidate locations. Review posted prices and independently confirm commercial access. Historical regional observations and station snapshots show separate timestamps.
4. Compare the same-volume net savings, reserve and delivery checks, and any gaps. **Financial Analytics** shows saved fuel scenarios alongside the original shipment estimate. **Overview** flags a projected reserve shortfall when it has a recent reading and a linked future trip.

Fuel Intelligence can read saved trips and retrieve public price data without a routing key. A new live route or a detour verification still needs the applicable routing workflow. [Fuel model and limits](docs/ARCHITECTURE.md#phase-8-fuel-optimization) · [Live validation](docs/DATA_SOURCES.md#phase-8-fuel-data-validation)


## What-if Analysis

Open **What-if Analysis**, select **Simulate this trip** in Trip Planner, or use **Simulate shipment** on a shipment. Choose the baseline, enter overrides, then save and compare. You can reopen or duplicate a scenario and compare it alongside a second saved scenario. Each result keeps its own baseline. The simulator works with saved evidence without a routing key.

- Adjust the departure or delivery window, select a saved route and alternate vehicle, and change price, consumption, revenue, costs, cargo and modeled capacity.
- Compare estimated profit, margin, operating costs, travel time, fuel and weather-flagged distance. Use the ±10% one-variable sensitivity table and zero-contribution thresholds for revenue, diesel and consumption.
- Use a tested departure to reuse its saved forecast, or enter an explicitly hypothetical condition. Trips with no matching weather evidence show unknown exposure. Company inputs and hypothetical values have distinct source labels.

Scenarios are stored separately. Saving or duplicating a what-if makes no changes to shipments, vehicle assignments, fleet records or saved trip results. [Simulator architecture and limits](docs/ARCHITECTURE.md#phase-9-business-scenario-simulator)

## Roadmap

The foundation, end-to-end pilot, comparison interface, shipment management, fleet management, seven-day predictive planning, proactive intelligence, fuel optimization and the business scenario simulator are implemented. Live restriction avoidance still needs a confirmed restriction control. Comprehensive refinement remains a future phase.

The project demonstrates API integration, reproducible data ingestion, spatial and temporal joins, source lineage and explainable decision support. [MIT License](LICENSE)
