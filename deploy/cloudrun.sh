#!/usr/bin/env bash
# Deploy ResQOS to Google Cloud Run (HTTPS, so phone/tablet microphones work).
# Usage: PROJECT=my-gcp-project [PROJECT_NUMBER=123...] [REGION=asia-south1] ./deploy/cloudrun.sh
# Uses Vertex AI with the service's own Google Cloud identity (no API key). Reads CAM_* from .env if present.
# The project needs billing enabled.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${PROJECT:?set PROJECT to your GCP project id}"
REGION="${REGION:-asia-south1}"
REPO=resqos
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPO/resqos:$(date +%Y%m%d-%H%M%S)"
[ -f .env ] && { set -a; . ./.env; set +a; }

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com aiplatform.googleapis.com --project "$PROJECT"
# Cloud Run's default service account calls Vertex AI
PROJECT_NUMBER="${PROJECT_NUMBER:-$(gcloud projects describe "$PROJECT" --format 'value(projectNumber)')}"
SA="$PROJECT_NUMBER-compute@developer.gserviceaccount.com"
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" --role roles/aiplatform.user --condition None --quiet >/dev/null ||
  echo "warning: could not confirm the Vertex AI role for $SA (fine if it was granted on an earlier deploy)"
gcloud artifacts repositories describe "$REPO" --location "$REGION" --project "$PROJECT" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$REPO" --repository-format docker --location "$REGION" --project "$PROJECT"
gcloud builds submit --tag "$IMAGE" --project "$PROJECT" .

# Simulated external sources (fleet, hospitals, protocols)
gcloud run deploy resqos-sources --image "$IMAGE" --region "$REGION" --project "$PROJECT" \
  --command uvicorn --args "simsources.main:app,--host,0.0.0.0,--port,8080" \
  --set-env-vars "RESQOS_SIM_TIME_SCALE=${RESQOS_SIM_TIME_SCALE:-4},RESQOS_SIM_DESK_RESPONSE_S=${RESQOS_SIM_DESK_RESPONSE_S:-5}" \
  --min-instances 0 --max-instances 1 --allow-unauthenticated --quiet
SOURCES_URL=$(gcloud run services describe resqos-sources --region "$REGION" --project "$PROJECT" --format 'value(status.url)')

# App: one instance holds the live case, so cap at one; long timeout for voice WebSockets
ENV_FILE=$(mktemp); trap 'rm -f "$ENV_FILE"' EXIT
cat > "$ENV_FILE" <<EOF
RESQOS_SOURCES_URL: "$SOURCES_URL"
GOOGLE_CLOUD_PROJECT: "$PROJECT"
RESQOS_LIVE_LOCATION: "${RESQOS_LIVE_LOCATION:-asia-south1}"
RESQOS_TEXT_LOCATION: "${RESQOS_TEXT_LOCATION:-global}"
RESQOS_TRANSPORT_TIME_SCALE: "${RESQOS_TRANSPORT_TIME_SCALE:-}"
CAM_YOUTUBE_ID: "${CAM_YOUTUBE_ID:-}"
CAM_START: "${CAM_START:-0}"
CAM_END: "${CAM_END:-0}"
EOF
gcloud run deploy resqos --image "$IMAGE" --region "$REGION" --project "$PROJECT" \
  --env-vars-file "$ENV_FILE" --port 3000 --memory 1Gi --cpu 1 \
  --min-instances 0 --max-instances 1 --session-affinity --timeout 3600 \
  --allow-unauthenticated --quiet
gcloud run services describe resqos --region "$REGION" --project "$PROJECT" --format 'value(status.url)'
