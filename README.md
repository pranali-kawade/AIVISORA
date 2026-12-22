# AiVisora

Audit how brands appear in AI answers, inspect the website evidence behind findings, and plan changes to verify in a follow-up run.

## System architecture

```mermaid
flowchart TD
    UI[Next.js workspace] -->|POST /audits/stream or /projects/:id/runs| API[FastAPI: select configured collectors]
    API --> P[Prepare saved or generated buyer questions]
    P --> E[Site evidence: Firecrawl, model synthesis, verified citations]
    P --> M[Model recall: enabled OpenAI, Claude, and/or Gemini collectors]
    P --> S[OpenAI web search: direct OpenAI key]
    E --> A[Identify competitors, analyze answers, measure visibility, gather site evidence, diagnose and plan actions]
    M --> A
    S --> A
    A --> R[FastAPI result handling]
    R -->|Stream stage results during the run| UI
    R -->|Write saved-project runs at finish| DB[(SQLite)]
    UI -->|GET /projects/:id| H[FastAPI: read history and match comparable answers]
    DB --> H
    H -->|Saved report and comparison| UI
```

## Review a question benchmark

In **Projects & settings**, open **Review the Noise benchmark**. The draft pairs
each question with a public source, the original wording or topic, a buyer intent,
and the reason for including it. Review or edit the questions, then approve the
set to save it as a separate project. Saving does not start a run. The source
references explain question selection and are distinct from answer citations.
This benchmark does not estimate search demand.

## Run locally

Use Python 3.11+ and Node.js 20.9+. From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
python -m uvicorn api.main:app --reload
```

In a second terminal:

```bash
npm --prefix web ci
npm --prefix web run dev
```

Open http://localhost:3000 and configure a live audit. For OpenAI and Claude through [AeroLink](https://aerolink.lat/docs), set `AEROLINK_API_KEY`, `AEROLINK_OPENAI_MODEL`, and `AEROLINK_ANTHROPIC_MODEL` in the backend's `.env`. Copy the exact model IDs from AeroLink API Access. Restart the backend and select **Model recall benchmark**. OpenAI API web search uses its own direct `OPENAI_API_KEY`. API keys stay on the backend. For an API on another host, set `NEXT_PUBLIC_API_BASE_URL` in `web/.env.local`.

```bash
PYTHON_DOTENV_DISABLED=1 python -m unittest discover -s tests
npm --prefix web run lint
npm --prefix web run build
```

The default API binds to the local workstation. For a deployment, serve the web app and API behind an authenticated same-origin reverse proxy. Set `NEXT_PUBLIC_API_BASE_URL=/api` and have the proxy strip the `/api` prefix before forwarding to FastAPI. If `AEO_RADAR_ACCESS_TOKEN` is set, the proxy must inject it as an upstream bearer token after authenticating the user. Keep that token out of frontend variables. The API has a per-process limit on audit, draft, fan-out, and preview requests (`AEO_RADAR_REQUESTS_PER_MINUTE`). Apply per-user limits at the proxy and restrict backend egress for public deployments.

## Noise case study

Run `python -m scripts.seed_noise` from the repository root (with the same
`AEO_RADAR_DB` as the API, if set). Open the Noise project and click
**Run tracked questions**. The case uses Firecrawl Search to retrieve public
page excerpts and a configured model to synthesize answers. Citations attach retrieved passages by ID so the model cannot invent their text or URLs. These are
AiVisora-generated answers over retrieved evidence.

The NoiseFit Buzz question searches Noise’s domain for the exact product and calling documentation. The proposed copy appears only when a retrieved first-party passage verifies the Bluetooth connection requirement.

Overview compares two saved runs using only usable answers with the same
question, collection source, model, and location. Unmatched answers are
reported separately. A comparison shows observed changes between runs.

## Measurement and tracking

- **Model recall benchmark** asks selected model APIs plain questions. Provider, model, answer availability, and citation coverage are reported.
- **OpenAI API web search** uses the configured search model and an optional country. It uses API credits and records API observations separately from model recall or sample data.
- **Saved projects** retain editable prompts, full answer and citation evidence, run history, and recorded changes in `data/results/radar.sqlite3` by default. Save a prompt set, rerun it to establish a baseline, and repeat after making a change. Comparisons require matching prompt text, configuration, and model identifiers. Branded and unbranded prompts have separate results.
- Enable weekly runs per project. The backend checks for due projects while it is running. It runs an overdue project once when it comes back online. Failed runs and discovery mention-rate changes appear in the project history.
