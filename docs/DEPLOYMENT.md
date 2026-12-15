# Host the FreightIntel demo on Render

The Blueprint creates a single **Free** Python web service in Virginia. It installs the package, starts the hosted demo entry point on Render's assigned port, and checks readiness at `/healthz`. Deploys from `main` wait for CI checks on subsequent commits. The local app keeps its existing entry point, data directory and optional authenticated provider workflows.

## Connect your account

1. Create a free [Render account](https://dashboard.render.com/register).
2. In **Account Settings → Git Deployment Credentials → Add credential**, connect GitHub. Where GitHub offers repository selection, grant access only to `Astrorafy/freight-intelligence`. [Render account setup](https://render.com/docs/your-first-deploy)

## Deploy the Blueprint

3. In the Render dashboard, choose **New → Blueprint**, connect `Astrorafy/freight-intelligence`, and select `main` and the root `render.yaml`.
4. Review the resources before selecting **Deploy Blueprint**. Confirm the preview contains one **Free** web service and no disks or databases. Leave routing keys and other optional secrets unset. Once the first deploy is live, copy the public HTTPS service URL from the dashboard. [Blueprint configuration](https://render.com/docs/blueprint-spec)

## Verify before linking

- Check the public service URL and `/healthz`. Confirm the Planner loads both archived routes, shows historical forecast evidence and displays **No verified option**.
- Open all nine workspaces. In a separate browser profile or private window, confirm a shipment, fleet edit or scenario from the first browser is absent. Changes in different tabs of the same browser profile share the same workspace.
- Confirm live routing and the public benchmark refresh are unavailable. Test a keyless fuel comparison and what-if scenario using fictional inputs.
- After a restart, reload an existing tab. A new isolated workspace should open with the original example data. Check the previous edits are gone and the public banner explains the reset.
- After verification, add the confirmed HTTPS URL as a prominent **Live Demo** link in the README. Leave the `v1.0.0` tag unchanged.

## Data, privacy and capacity

Each browser gets an opaque session cookie and its own temporary SQLite files, seeded automatically from the packaged example data and dated provider excerpts. Browser sessions expire after 45 minutes and have a limit of 100 edit requests. The server bounds concurrent requests and temporary workspaces. A busy instance may ask visitors to retry. Same-origin write checks and a browser content security policy help protect sessions. Use fictional inputs only.

Provider credentials and local operational files are unnecessary for deployment. Server-side live routing and fuel data refresh are blocked in the public entry point. Optional OpenStreetMap background tiles load from the visitor's browser. The published archive retains the same provenance and restrictions as the local keyless demo.

Render Free services can sleep after 15 minutes without inbound traffic. A cold start can take about a minute. Temporary changes are lost when a service sleeps, restarts, or redeploys. Fresh visits automatically receive new demo data. This setup uses no paid services or durable visitor storage. [Render Free limits](https://render.com/docs/free)
