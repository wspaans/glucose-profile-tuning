# glucose-profile-tuning

Guided, human-in-the-loop oref0-autotune workflow: trigger an analysis
against Nightscout, review the proposed pump profile against the current
one with the underlying estimations visible, selectively accept/adjust
values, and stage the result in Nightscout for manual (or opt-in
automatic) activation in AndroidAPS.

Companion project to [`glucose-dashboard`](../glucose-dashboard) (reporting
only, read-only) — kept as a separate repo/deployment because this one
writes data that influences real insulin dosing. See
[docs/design-profile-tuning.md](docs/design-profile-tuning.md) §2 for the
full isolation rationale.

## Structure

```
service/   Node/Express microservice — deployed to LXC 102 ("autotune").
           Wraps the oref0 toolkit already baked into
           ghcr.io/houthacker/nightscout-autotune (analysis + staging),
           owns the Nightscout write token and the SQLite audit database.
app/       Streamlit frontend — deployed to LXC 120 ("glucose-app"),
           alongside glucose-dashboard. Stateless: holds no Nightscout
           credentials, talks only to `service/` over a bearer-token API.
docs/      requirements-profile-tuning.md, design-profile-tuning.md, and
           reference/ (hand-maintained function reference, kept in sync
           with the code's own docstrings/JSDoc — see reference/service.md
           and reference/app.md).
```

## Local development

**Service:**
```
cd service
cp .env.example .env   # fill in AUTOTUNE_SERVICE_API_KEY, NS_HOST, NS_TOKEN
npm install
npm test
npm start
```

**App:**
```
cd app
cp .env.example .env   # fill in AUTOTUNE_SERVICE_URL, AUTOTUNE_SERVICE_API_KEY,
                        # AUTOTUNE_APP_PASSWORD_HASH
pip install -r requirements.txt
pytest tests/
streamlit run app.py
```

## Deployment

Gitea Actions pipeline (`.gitea/workflows/pipeline.yml`) tests both
subprojects (also on pull requests — this pipeline can end in a write to a
real medical-data store, so it gates merges, not just pushes), runs
SonarQube, builds+Trivy-scans+pushes both images, then deploys `service/`
to LXC 102 (`/opt/autotune-service`, `docker-compose.service.yml`) and
`app/` to LXC 120 (`/opt/autotune-app`, `docker-compose.app.yml`) via SSH.
