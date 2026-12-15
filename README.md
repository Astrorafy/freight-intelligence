<p align="center"><img src="src/freight_intelligence/static/freightintel-mark.png" alt="" width="72" height="72"></p>

# FreightIntel

**Predictive Freight Intelligence**

*Smarter routes. Lower costs. Informed decisions.*

[![Live Demo](docs/live-demo-button.svg)](https://freightintel.onrender.com/)

Explore all nine workspaces without an account or an API key. The hosted demo uses temporary example data and may take a minute to wake up.

FreightIntel is a local decision-support application for small and midsize trucking companies in Québec. On the **Boucherville–Saint-Hyacinthe** pilot corridor, it compares truck routes and departure times by delivery requirements, road restrictions, forecast exposure and estimated trip contribution. Each result explains the evidence behind it and identifies gaps that require review.

[Run the demo locally](#run-the-keyless-demo) · [Explore the workspaces](#workspaces) · [Read the V1.0 release notes](docs/RELEASE_NOTES.md)

![Intelligent Trip Planner showing two archived truck routes, estimated trip metrics and the No verified option state](docs/screenshots/trip-planner.png)

## The dispatch decision

1. Start with a shipment and a saved vehicle, or enter a truck profile, stops, departure times and operating assumptions.
2. Inspect delivery feasibility, road restrictions and evidence gaps before comparing forecast exposure and estimated contribution.
3. Review the route and departure trade-offs side by side. Missing weather remains **Unknown**. If no candidate clears the pilot checks, FreightIntel displays **No verified option**.
4. Explore a fuel stop or a separate what-if scenario to see how proposed changes affect costs without modifying the original shipment.

## Workspaces

The screenshots show the keyless demo with fictional company records and dated public-provider evidence. Fuel and what-if examples use explicitly labelled assumptions.

| Workspace | What you can see |
| --- | --- |
| [Overview](docs/screenshots/overview.png) | Upcoming work, evidence gaps and actionable recommendations with history. |
| [Shipments](docs/screenshots/shipments.png) | Searchable shipment records, pickup calendar, vehicle assignments and linked trip analysis. |
| [Fleet](docs/screenshots/fleet.png) | Truck specifications, maintenance, availability, utilization and company fuel inputs. |
| [Intelligent Trip Planner](docs/screenshots/trip-planner.png) | Interactive routes, estimated arrivals, forecast exposure, costs and road review. |
| [Weather Intelligence](docs/screenshots/weather.png) | Route passage timelines, hourly and extended guidance, hazard severity and coverage. |
| [Road Intelligence](docs/screenshots/roads.png) | Trucking-network evidence, restrictions, warnings and ambiguous geometry matches. |
| [Fuel Intelligence](docs/screenshots/fuel.png) | Company inputs, optional public benchmarks and same-volume savings after detour costs. |
| [Financial Analytics](docs/screenshots/finance.png) | Estimated shipment contribution, cost components and linked fleet and fuel economics. |
| [What-if Analysis](docs/screenshots/what-if.png) | Saved baseline comparisons, profit sensitivity and break-even thresholds. |

## Run the keyless demo

Requires **Python 3.11 or newer**. Clone the repository and run these commands from its root in PowerShell.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install '.[web]'
Remove-Item Env:ORS_API_KEY -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -m freight_intelligence.demo --data data/demo
.\.venv\Scripts\python.exe -m freight_intelligence.web --data data/demo
```

Open [FreightIntel on localhost](http://127.0.0.1:8000). On macOS or Linux, create the environment with `python3 -m venv .venv`, use `.venv/bin/python` for the Python commands and clear a previously exported key with `unset ORS_API_KEY`. If demo data already exists, skip initialization to reopen it or choose a new directory in both commands. Use `--port` if port 8000 is occupied.

The Planner opens with two archived truck routes and saved comparisons. Start there, then inspect the matching Weather and Road workspaces. Open Shipments and Fleet for fictional company records. Initialize and browse the saved demo without a routing key. The map may request optional OpenStreetMap tiles.

Live routing requires a HeiGIT key. Use the masked PowerShell prompt in the [user guide](docs/USER_GUIDE.md#start-the-local-web-app). The key stays server-side. Keep the local data directory and any generated reports private.

## Architecture and analytical approach

| Layer | Role |
| --- | --- |
| Providers | HeiGIT supplies HGV route candidates. ECCC supplies weather guidance. Québec trucking-network and road-warning data support screening. Régie de l’énergie diesel data is an optional benchmark. |
| Analytical engine | Python and Shapely screen spatial matches, estimate passage windows, classify forecast exposure and calculate fuel, labour, distance and fixed costs. |
| Evidence and persistence | SQLite preserves provider snapshots, comparisons and company records. JSON reports carry source references, timing and gaps. The demo ships with derived excerpts. |
| Interface | FastAPI and Uvicorn serve a local API. HTML, CSS and JavaScript power the dark-mode workspaces. Leaflet renders routes and weather samples. |
| Verification | GitHub Actions checks Windows and Linux on Python 3.11 and 3.14, including tests, keyless demo setup, dependency checks and a redacted Git history scan. |

The same forecast evidence feeds trip comparison, shipment planning, fleet suitability, fuel context and recommendations. The project demonstrates API integration, reproducible ingestion, spatial and temporal joins, data lineage, scenario modeling and explainable business intelligence.

[Technical architecture](docs/ARCHITECTURE.md) · [Source validation and attribution](docs/DATA_SOURCES.md) · [User guide](docs/USER_GUIDE.md)

For maintainers, the [Render deployment guide](docs/DEPLOYMENT.md) covers hosting the isolated, keyless portfolio demo.

## Known limitations

- **Road screening is advisory.** Nearby ramps, intersections and parallel roads can create ambiguous matches. Coverage gaps require review. HeiGIT accepted an authenticated avoidance polygon, and the route that already avoided it was returned again. A documented prohibition triggering a distinct automatic reroute remains unverified. Local-service exemptions require evidence.
- **Forecast detail decreases with lead time.** Up to seven days of planning uses local hourly guidance when available and coarser GDPS guidance farther out. GDPS evidence has approximately 15 km spatial resolution and six-hour windows. Partial, stale and historical forecast evidence remains visible with its limits.
- **Trip economics are estimates.** Diesel benchmarks are regional, company inputs are user-entered, and station access requires confirmation. Profit and fuel cost remain unknown if required inputs are missing. Forecasts do not automatically change fuel consumption.
- **The app is a local portfolio pilot.** Shipment status, odometer and maintenance records are manual. There is no GPS tracking. The product does not certify dispatch readiness. The archived demo has no verified dispatch option.

[Release QA and remaining validation](docs/RELEASE_QA.md) · [MIT License](LICENSE)
