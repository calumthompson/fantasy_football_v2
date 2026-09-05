# fantasy-football

Fantasy football analytics package.

## Setup

```bash
poetry install
```

## Usage

### Streamlit Community Cloud updates

Deploy `app/streamlit_app.py` from the `main` branch. Once Community Cloud
syncs a new commit into the checkout, the app detects the changed commit on
two consecutive five-second checks and restarts the Python process. This
reloads all imported Python modules, model objects and in-memory caches.
Connected sessions reset and reconnect during the restart.

The watcher starts on the first app run and continues without browser
interaction. It watches the deployed checkout, not GitHub, and does not pull
code or reinstall dependencies. Dependency changes remain managed by
Community Cloud. Local feature branches are ignored; detached checkouts
(as used by deployment systems) are supported.

After first deploying this restart mechanism, reboot the app once through
Community Cloud's **Manage app → Reboot app** to ensure it is running.

```python
import fantasy_football
```

### FPL API

The API client downloads the core FPL dataset and validates it before returning
Pydantic models.

```python
from fantasy_football.fpl_api import FPLAPIClient

snapshot = FPLAPIClient().load_full_snapshot()

for player in snapshot.players[:5]:
    print(player.web_name, player.last_season_performance)
```

### Live upcoming-fixture predictions

```python
from fantasy_football.model import predict_upcoming_fixtures_from_fpl

predictions = predict_upcoming_fixtures_from_fpl()
print(predictions.head(20))
```
