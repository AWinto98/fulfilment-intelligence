# Fulfilment workspace

Run the Streamlit app and the read-only FastAPI service locally. The included synthetic walkthrough uses three invented mornings and requires no API key, PostgreSQL instance, model downloads or provider account. Keep both services on loopback.

## Start

From the repository root, use Python 3.12 and uv. The UI pins are separate to preserve the original modelling lockfile.

```sh
uv sync --locked
uv pip install -r requirements-api.txt -r requirements-api-test.txt -r requirements-ui.txt
scripts/ui.sh
```

Open [the local application](http://127.0.0.1:8501). Stop with Ctrl+C. The launcher creates and reuses `artifacts/api/ui-demo-v1.sqlite` using the investigation fixture. It refuses an occupied API port. To use other ports, run `API_PORT=8012 UI_PORT=8502 scripts/ui.sh`. The default ports are 8011 and 8501.

To connect to an existing local [operations API](api.md), start that service separately and run `API_PORT=8000 scripts/ui.sh external`. This mode can display historical operational data in your browser. Do not expose it on a shared network. Use the matching explanation cache and model on the API server for model factors. Missing explanations leave the SQL queue usable.

## Walkthrough

1. Open **Overview** for 1 May 2018 at 09:00. Deadline-first selects 100 of 120 eligible orders. All 100 lack a recorded handoff. Both rules select 80 of the same orders. Generate the cited offline briefing below the preview.
2. Open **Risk queue**. Apply 50 slots and observe zero shared orders. Reset to 100. Filters narrow the current selection. Switching strategy or capacity requests fresh ranks from the API. A scenario never overwrites the original 100-slot run.
3. Select Milestones and open O1. Check the recorded approval, exclusive deadline and policy evidence. The order was approved exactly 72 hours before cutoff. Demo dispatch v2 requires more than 72 hours. A suggested seller check does not authorise contact.
4. Open **Sellers**. Compare 1 April and 1 May. Observed late share rose from 5% to 10% across overlapping cumulative histories of 20 and 30 deliveries. The other seller has only four observations. The displayed rate is withheld below 20 observations. Seller numbers identify representatives within this queue. O1 always means rank one in the current selection.
5. In **Copilot**, try a capacity comparison, investigate a selected order or explicitly prepare an internal draft. The guided prompts use scripted provider turns and the local evidence tools. No free-form live model or sending service is connected. Drafts follow the recorded queue route. Check policy separately and respect manual review. Change to 2 May and verify the empty queue and cleared conversation.
6. Open **Performance** to compare the original historical rankings and the [offline AI benchmark](../reports/evaluation.md). The benchmark requires a matching aggregate checksum. The measurements stay outside tool requests. Live usage and cost remain unknown.

All operational pages depend on the local API. Performance reads local retrospective aggregates within the same workspace. If the service is unavailable, restore it and choose Retry. Changing the run, date, strategy or capacity clears prior evidence, drafts and session-only review marks. Refreshing the browser starts a new session.

## Check the interface

Run the unit tests with `.venv/bin/python -m pytest -q`. With the synthetic app running, use a second terminal and a local Chrome installation for the optional browser smoke test.

```sh
uv pip install playwright==1.66.0
.venv/bin/python scripts/check_ui.py --images artifacts/ui/screens
```

The walkthrough checks keyboard navigation, the alternate display and both ways back, local actions, scenario changes, the offline demonstration, date changes and the narrow layout. Screenshots stay under ignored artifacts. [Desktop preview](../reports/figures/workspace.png).
