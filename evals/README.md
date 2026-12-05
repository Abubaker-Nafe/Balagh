# Phase 4 evaluation

[The fixed corpus](fixtures/cases.v1.json) contains 30 synthetic cases. The six tuning cases and 24 held-out cases have separate report histories. Each case states the incident scenario, expected department, expected priority or abstention, and expected duplicate IDs before the live runs. The [policy snapshot](fixtures/policy.v1.json) matches the seeded demo policy through an automated check.

## Comparison

- Routing compares the submitted-category mapping with two evidence-based suggestions. The latter suggest a department when validated observations support one issue type. They abstain when there is no clear department or both issue types qualify.
- Priority uses the application's policy rules for the submitted category. The two runs use the same Groq model and settings, with the confirmed description alone or with the supplied photo observation. When a case has no observation, the runner reuses the text result. The observations are staged text. The evaluation measures their contribution to triage and uses the earlier Phase 2 walkthrough for evidence about speech and vision.
- Duplicate ranking uses confirmed descriptions in both runs. Same-municipality, same-category reports qualify if they precede the report by at most three days, are within 150 meters, and have no repair before the new report. The two runs apply the same minimum text score of 0.35 and return the highest three candidates using the same distance and time weights. The hybrid run adds half the positive difference between semantic similarity and lexical overlap to the lexical score. The optional model runs on CPU. [FastEmbed models](https://qdrant.github.io/fastembed/examples/Supported_Models/)
- Duplicate recall counts labeled duplicate IDs found in the first three suggestions. A false match is a case labeled with no duplicate that receives at least one suggestion. The results also count irrelevant suggestions across all cases. Unsupported urgent priorities exceed the labeled severity. A missed urgent priority falls below the labeled severity or abstains.

## Run the checks

From the repository root, with the test database configured as described in the [project README](../README.md#automated-checks).

```text
python -m pytest -q tests/test_eval.py tests/test_duplicates.py
python -m pytest -q
```

For the live run, use `GROQ_API_KEY` from the environment or the ignored `.env` file. Run the tuning split first and keep the settings fixed for the final split. Only synthetic case text and staged observations are sent to Groq. The runner reads the fixtures directly and needs no database connection.

```text
python -m pip install -e ".[embeddings]"
python -m evals.run --split tuning --output evals/results/tuning-replay.json
python -m evals.run --split final --output evals/results/final-replay.json
```

The verified run used Docker because the native Windows ONNX Runtime failed to load on the test workstation. The Docker build caches the public embedding model and the evaluation container receives only the Groq settings.

```powershell
docker build --build-arg BALAGH_BUILD_EMBEDDINGS=true --tag balagh:phase4-eval .
@'
import os
from pathlib import Path
import subprocess

from dotenv import dotenv_values

env = dict(os.environ)
local = dotenv_values(".env")
for name in ("GROQ_API_KEY", "GROQ_TRIAGE_MODEL"):
    if not env.get(name) and local.get(name):
        env[name] = local[name]

eval_dir = Path("evals").resolve()
for split in ("tuning", "final"):
    subprocess.run(
        [
            "docker", "run", "--rm",
            "--mount", f"type=bind,source={eval_dir},target=/app/evals",
            "--env", "GROQ_API_KEY", "--env", "GROQ_TRIAGE_MODEL",
            "--env", "HF_HUB_OFFLINE=1",
            "balagh:phase4-eval", "python", "-m", "evals.run",
            "--split", split, "--output", f"evals/results/{split}-replay.json",
        ],
        env=env,
        check=True,
    )
'@ | .\.venv\Scripts\python.exe -X utf8 -
```

The result JSON contains the split, case IDs, labels, predictions, raw counts, fixture hashes, and provider settings. Groq output can vary between runs. See the [recorded results](RESULTS.md) for the interpretation of the held-out run.

## Optional worker setting

Live department assignment uses the submitted category and configured department mapping. To try semantic duplicate matching in Compose, set `BALAGH_BUILD_EMBEDDINGS=true` and `DUPLICATE_EMBEDDINGS_ENABLED=true` in the ignored `.env`, then rebuild the image and recreate the worker. With Supabase, use both Compose files.

```powershell
docker compose -f compose.yaml -f compose.supabase.yaml build worker
docker compose -f compose.yaml -f compose.supabase.yaml --profile tunnel up -d --wait api worker
```

The worker uses the model from the image cache. It falls back to the lexical ranker when the model is unavailable. Staff still decide whether to link a suggested duplicate.
