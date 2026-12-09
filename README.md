# Freight Intelligence

Freight Intelligence is a local web application for comparing freight routes and departure times on the **Boucherville–Saint-Hyacinthe** pilot corridor in Québec. It brings together truck routing, weather forecasts, road restrictions and shipment economics so a dispatcher can see why a candidate is excluded, requires review or passes the pilot checks.

## What it does

- **Trip Planner** — Configure truck entrances, a five-axle vehicle, two or more departure times, a delivery window, and shipment and operating costs. Compare route maps, estimated arrivals, forecast exposure and estimated profit.
- **Road Intelligence** — Screen routes against Québec trucking-network records and road warnings. Build bounded HeiGIT avoidance requests for confirmed matches to prohibited links and screen any returned routes again. Inspect ambiguous matches and source coverage separately.
- **Weather Intelligence** — Match Environment and Climate Change Canada forecasts to expected passage windows. Show severity, nominal and buffer-only exposure, and uncovered distance.
- **Financial Analytics** — Trace estimated profit to fuel, labor, distance costs and fixed costs. Use a dated Montérégie diesel benchmark when available, with a clearly labeled optional fallback.
- **Overview and run history** — Reopen saved comparisons and trace their estimates to stored provider snapshots. A run with no qualifying candidate shows **No verified option**.

## Start the Phase 3 web app

Requires Python 3.11 or newer. From the project directory in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[web]'
.\.venv\Scripts\python.exe -m freight_intelligence.web
```

Open [Freight Intelligence](http://127.0.0.1:8000). On Linux or macOS, use `.venv/bin/python` in place of the PowerShell virtual environment path. Use `--port` to select a different port and `--data` to select a local data directory.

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

## Architecture

| Layer | Implementation |
| --- | --- |
| Application | FastAPI and Uvicorn serve a local API and a same-origin frontend built with HTML, CSS and JavaScript. |
| Map | Leaflet renders candidate geometry and forecast samples. OpenStreetMap provides optional background tiles. |
| Analytical engine | Python and Shapely validate the truck profile, compare route geometry with road records, estimate passage times, classify weather exposure, and calculate trip costs. |
| Evidence | SQLite stores runs, source snapshots, route candidates and comparison records. JSON reports expose analytical details and source gaps. |

The web app and CLI use the same engine. Road and delivery constraints take precedence, then comparisons preserve trade-offs between weather exposure and profit. Weather assessment is a shared input designed for future scheduling, fleet assignment, refuelling and scenario analysis. [Architecture](docs/ARCHITECTURE.md) · [Data sources and live validation](docs/DATA_SOURCES.md) · [OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/)

## Pilot limits

- The application accepts pickup and delivery coordinates in the two pilot areas. Through traffic is the default. A local-service claim requires stop-specific evidence and remains subject to review.
- Road matching is geometric. Nearby ramps, intersections and parallel roads can produce ambiguous matches. Published restrictions, posted signs and conditions at dispatch still need review. An authenticated HGV run has been validated. A live avoidance request that returns a distinct detour and passes independent MTMD re-screening remains to be validated.
- The pilot compares weather using hourly city forecasts. Forecast severity is advisory, and missing or unclassified weather is reported as unknown. Seven-day planning is a product target that still requires validation of longer-range data.
- Financial results are estimates driven by configured assumptions. The latest usable published Montérégie diesel average takes precedence over an explicit fallback.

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

## Roadmap

The foundation, end-to-end pilot and local web interface are implemented. Next work is to validate live restriction avoidance, refine road matching, and verify longer-range forecast coverage before expanding to fleet, shipment and fuel planning.

The project demonstrates API integration, reproducible data ingestion, spatial and temporal joins, source lineage and explainable decision support. [MIT License](LICENSE)
