# ResQOS

A voice-first 108 emergency system that stays with one emergency from the first call to the hospital bed.

One shared case record powers three screens:

| Screen | URL | Who uses it |
|---|---|---|
| Caller phone | `/caller` | The caller talks in any language. The map (top half) shows the location pin and the arriving ambulance. Later it becomes the family view. |
| Crew tablet | `/crew` | The ambulance crew sees the patient camera, vitals logged by voice, hospital finder status and protocol coaching. |
| Hospital desk | `/hospital` | The ER desk sees the incoming ambulance, the live patient document and the request to accept or refuse. |

## What happens in a case

1. **Location.** Browser GPS gives a rough area. Landmarks from the caller's speech are matched to real OpenStreetMap places, and code asks one narrowing question at a time until a single pin is left.
2. **Dispatch.** The free ambulance with the shortest road time is assigned. The ETA comes from the routed path, and the ambulance moves along the road on the map.
3. **While waiting.** The caller gets first-aid guidance and is asked about the patient. Everything streams to the crew tablet, translated into the crew's language.
4. **On scene.** The hospital finder ranks hospitals by listed capability and road time, then sends requests in order. Refusals come from each hospital's live state and are shown with the reason. The crew calls out vitals aloud. When they say they are done, in any wording, the system reads back a summary. Only after the crew confirms is the patient document sent to the accepting hospital.
5. **En route.** The patient camera starts. The coach watches the frames, speaks up when something needs attention, and answers only from a cited protocol set. The crew ends coaching in their own words.
6. **Family.** The caller's phone switches to calm, factual updates. It shows destination and ETA, and answers questions from the case record only.

Languages are detected from speech. Nothing is fixed to one language, and code-mixed speech (Hinglish, Gujlish, etc.) works.

## Run

```bash
cp .env.example .env      # optional: set an AI backend for live voice
docker compose up --build
```

Open http://localhost:3000. Without an AI backend, all three screens, the map, routing and the simulated sources still work, and the voice controls show "key not set".

Microphones on phones and tablets need HTTPS, so for multi-device use, serve the app behind HTTPS. `deploy/cloudrun.sh` deploys both services to Google Cloud Run with Vertex AI.

### Configuration (`.env`)

| Variable | Purpose |
|---|---|
| `GOOGLE_CLOUD_PROJECT` | Enables live voice and text tasks through Vertex AI, using the runtime's Google Cloud credentials (no key). On Cloud Run this is the service account. |
| `RESQOS_LIVE_LOCATION`, `RESQOS_TEXT_LOCATION` | Vertex AI regions for the Live model (default `asia-south1`) and the text model (default `global`) |
| `GEMINI_API_KEY` | Alternative backend for local use, used only when `GOOGLE_CLOUD_PROJECT` is empty |
| `CAM_YOUTUBE_ID`, `CAM_START`, `CAM_END` | Patient camera clip (seconds) shown on the crew tablet from the en-route phase |
| `RESQOS_SIM_TIME_SCALE` | How much faster than real time the simulated ambulances move |
| `RESQOS_LIVE_MODEL`, `RESQOS_TEXT_MODEL` | Model overrides |

## Architecture

```
docker compose
 ├─ app (port 3000)      FastAPI + built React UI
 │    ├─ case store       one record per case, events, WebSocket fan-out to all screens
 │    ├─ voice gateway    one realtime voice session per device, with tools over the case
 │    ├─ deciders         landmark scorer, question picker, ambulance choice, hospital ranking,
 │    │                   read-back gate (plain code; the model extracts, code decides)
 │    └─ routing          road graph of the district, shortest path and ETA
 └─ sources (port 8081)  simulated external systems: fleet feed, hospital directory and desks,
                          protocol library
```

## Data

- **Real:** OpenStreetMap roads and places for Kamareddy district, Telangana (© OpenStreetMap contributors, ODbL). Map tiles are © OpenStreetMap.
- **Simulated sources** (labelled on screen): ambulance fleet positions, hospital directory with listed versus live capability, hospital desk decisions, and a protocol library. Each protocol entry cites its public source (IFRC, AHA, NICE, BTF, WHO, BTS). The protocol text is for demonstration and has not been clinically reviewed.
- No real patient data.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
(cd web && npm ci && npm run build)
.venv/bin/uvicorn simsources.main:app --port 8081 &
.venv/bin/uvicorn app.main:app --port 3000
```
