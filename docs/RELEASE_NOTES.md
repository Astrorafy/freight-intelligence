# FreightIntel V1.0 release notes

**Predictive Freight Intelligence**

*Smarter routes. Lower costs. Informed decisions.*

This first portfolio release brings together truck routing, weather guidance, road evidence and operating economics for a Québec trucking pilot. FreightIntel helps dispatchers compare trips on the Boucherville–Saint-Hyacinthe corridor and understand why a route or departure needs review.

## Highlights

- **Trip planning.** Compare configurable HGV routes and departures over a seven-day horizon. Review estimated arrivals, road screening, evidence coverage and trip contribution on an interactive map.
- **Shipment and fleet operations.** Manage shipments, save truck profiles, track manually entered maintenance and odometer records, and check assignments for payload, availability and scheduling conflicts.
- **Shared weather intelligence.** Explore expected passage windows, hazard severity and forecast freshness. Compare detailed hourly evidence with longer-range guidance wherever available.
- **Fuel and financial analytics.** Start with company fuel data. Compare refuelling scenarios after detour costs, use public benchmarks by choice, and trace estimated trip contribution to its inputs.
- **Recommendations and what-if analysis.** Review evidence-backed alerts with action links and history. Compare hypothetical routes, schedules and financial inputs against a saved baseline, including sensitivity and break-even analysis. Scenario records are stored separately from operational records.
- **Keyless demo.** Explore all nine workspaces using fictional company examples and dated public-provider excerpts. The application runs locally with SQLite. A HeiGIT key is required only for authenticated live routing.

## Known limitations

- The supported live pilot is the Boucherville–Saint-Hyacinthe corridor with a configurable five-axle diesel tractor-trailer. Road constraints, local access and coverage require review before dispatch.
- Restriction-aware rerouting is experimental and partially validated. An authenticated avoidance polygon was accepted and returned a route that already avoided it. A confirmed prohibition on an initial route triggering a distinct automatic alternative remains unverified. Proximity alone cannot establish which road or ramp a truck travels.
- Forecasts are advisory. Extended guidance has coarser geographic and temporal resolution. Incomplete, stale or historical evidence cannot establish favorable conditions.
- Fuel stops require independent confirmation of commercial access. Company prices and operating assumptions drive estimates, with optional regional benchmarks. Shipment status is manual and GPS tracking is outside the release scope.
- The demo uses historical route and forecast evidence. It displays **No verified option** because live road evidence is unavailable in the archived replay.

[Get started](../README.md#run-the-keyless-demo) · [Data provenance](DATA_SOURCES.md) · [Release QA](RELEASE_QA.md)
