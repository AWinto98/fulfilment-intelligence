# React workspace

Explore the five [fulfilment pages](application.md) in a local React and TypeScript client. The original Streamlit walkthrough remains available. Both use the same read-only operations API, ranking logic and offline evidence tools.

## Start the synthetic demo

Use Python 3.12, uv, Node.js and npm. The build was tested with Node 26.13.1 and npm 11.20.0. Run these commands in the repository root.

```sh
uv sync --locked
uv pip install -r requirements-api.txt -r requirements-api-test.txt -r requirements-ui.txt
npm --prefix frontend ci
npm --prefix frontend run build
scripts/web.sh
```

Open [the local workspace](http://127.0.0.1:5173/). The launcher starts a demo API on 8021 and a same-origin FastAPI gateway on 5173. Use DEMO_PORT and WEB_PORT to change ports. Ctrl+C stops both. The synthetic fixture is created locally on first use. No model download, private data or AI key is required.

## Include a historical run

Keep the demo API running and start a [prepared private replay](api.md#private-replay-from-the-saved-sql-exports) separately. For example, if Streamlit already has demo and historical services running on 8012 and 8014, run just the gateway in place of the standalone demo.

```sh
DEMO_PORT=8012 HISTORY_PORT=8014 scripts/web.sh external
```

Use the header selector or open [Historical replay](http://127.0.0.1:5173/?mode=history). The browser loads the selected source in a fresh session. External mode leaves existing APIs running on exit. Historical records stay local. Use trusted services on loopback only. This workspace has no authentication and must stay off shared networks. The client build contains no database, model or API credentials.

## Walkthrough

- On 1 May 2018, compare the synthetic 100 of 120 with the historical 100 of 2,650. The queues share 80 orders across strategies in the demo and three in the original historical run.
- Step between available mornings with the arrows. Click the date to open a calendar, then click the month heading to jump to another month or year. Unavailable days are disabled. Escape dismisses the calendar.
- Generate and regenerate the briefing at the bottom of Overview. The result appears in place.
- Open Risk queue, change capacity, filter by milestone and inspect an order. Use Up and Down to move through matching orders across pages. The timeline distinguishes missing records from observed milestones. Escape closes the side panel and returns focus to the selected row. Order aliases refer to ranks within the selection.
- Open the representative seller from the order, compare an earlier morning and investigate in Copilot. Drafts require human review and stay in the browser. The policy examples are synthetic in both modes. A changed run, morning, rule or capacity discards evidence, drafts and review marks.
- Performance shows the fixed historical comparison and offline evaluation. Changing capacity does not recompute the benchmark. History supports manual date selection. Automated playback remains separate.

## Verify and maintain

With the synthetic workspace running, install the test dependency and use local Chrome.

```sh
uv pip install playwright==1.66.0
.venv/bin/python -m pytest -q tests/test_web.py
.venv/bin/python scripts/check_web.py
```

Use `--history` with both services, the 455-morning run and its matching explanation cache to include the historical checks. The browser test also covers keyboard controls, narrow screens, reduced motion, retry and out-of-order requests. The [Streamlit checks](application.md) remain independent.

The client uses hash routes. POST /workspace takes a mode and optional selection. Evidence actions require the matching snapshot signature. The gateway checks the source and validates the snapshot again after an action. The browser cancels superseded requests. Refreshing clears in-memory state. Run `npm --prefix frontend run contracts` after changing the gateway schema, review the generated types and rebuild. Streamlit and React share local styles and the terminal script.
