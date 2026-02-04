#!/bin/bash

# Cloud Run deployment script for user-agent
# Includes VPC Connector and Redis (Memorystore) configuration

set -e

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-agent-build-challenge}"
SERVICE_NAME="user-agent"
SERVICE_ACCOUNT_NAME="abc-sa"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
# Use Artifact Registry instead of GCR
ARTIFACT_REGISTRY_REPO="user-agent"
IMAGE_NAME="${REGION}-docker.pkg.dev/${PROJECT_ID}/${ARTIFACT_REGISTRY_REPO}/${SERVICE_NAME}"

echo -e "${BLUE}🚀 Deploying ${SERVICE_NAME} to Cloud Run...${NC}"
echo -e "${BLUE}📍 Project: ${PROJECT_ID}${NC}"
echo -e "${BLUE}📍 Region: ${REGION}${NC}"
echo ""

# Check if Artifact Registry repository exists, create if not
if ! gcloud artifacts repositories describe ${ARTIFACT_REGISTRY_REPO} --location=${REGION} --project=${PROJECT_ID} > /dev/null 2>&1; then
  echo -e "${YELLOW}📦 Creating Artifact Registry repository...${NC}"
  gcloud artifacts repositories create ${ARTIFACT_REGISTRY_REPO} \
    --repository-format=docker \
    --location=${REGION} \
    --project=${PROJECT_ID}
  echo -e "${GREEN}✅ Repository created${NC}"
fi

# Configure Docker authentication for Artifact Registry
echo -e "${YELLOW}🔐 Configuring Docker authentication for Artifact Registry...${NC}"
gcloud auth configure-docker ${REGION}-docker.pkg.dev --quiet

# Copy shared module for Docker build
echo -e "${YELLOW}📁 Copying shared module...${NC}"
cp -r ../shared ./shared
echo -e "${GREEN}✅ Shared module copied${NC}"

# Build the Docker image locally
echo ""
echo -e "${YELLOW}📦 Building Docker image locally (for Cloud Run AMD64 platform)...${NC}"
docker build --platform linux/amd64 -t ${IMAGE_NAME} .
BUILD_RESULT=$?

# Cleanup shared copy
rm -rf ./shared

if [ $BUILD_RESULT -ne 0 ]; then
  echo -e "${RED}❌ Docker build failed!${NC}"
  exit 1
fi
echo -e "${GREEN}✅ Docker build successful${NC}"

# Push the image to Artifact Registry
echo ""
echo -e "${YELLOW}⬆️  Pushing image to Artifact Registry...${NC}"
docker push ${IMAGE_NAME}
if [ $? -ne 0 ]; then
  echo -e "${RED}❌ Image push failed!${NC}"
  exit 1
fi
echo -e "${GREEN}✅ Image pushed successfully${NC}"

# Base deploy command
DEPLOY_CMD="gcloud run deploy ${SERVICE_NAME} \
  --project=${PROJECT_ID} \
  --image=${IMAGE_NAME} \
  --platform=managed \
  --region=${REGION} \
  --allow-unauthenticated \
  --memory=1Gi \
  --cpu=1 \
  --timeout=300 \
  --max-instances=10 \
  --service-account=\"${SERVICE_ACCOUNT_NAME}@${PROJECT_ID}.iam.gserviceaccount.com\""

# Accumulate environment variables
# Include Vertex AI configuration for Google ADK (Gemini models)
ENV_VARS="AGENT_VERSION=0.1.0"
ENV_VARS="${ENV_VARS},GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"
ENV_VARS="${ENV_VARS},GOOGLE_CLOUD_LOCATION=${REGION}"
ENV_VARS="${ENV_VARS},GOOGLE_GENAI_USE_VERTEXAI=true"

# =============================================================================
# REDIS CONFIGURATION (GCP Memorystore)
# =============================================================================
echo ""
echo -e "${YELLOW}🔍 Checking Redis configuration...${NC}"

VPC_CONNECTOR_NAME="redis-connector"
REDIS_INSTANCE_NAME="${REDIS_INSTANCE_NAME:-a2a-session-redis}"

# Check if VPC Connector exists
if gcloud compute networks vpc-access connectors describe ${VPC_CONNECTOR_NAME} --region=${REGION} > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found VPC Connector: ${VPC_CONNECTOR_NAME}${NC}"
  
  DEPLOY_CMD="$DEPLOY_CMD \
    --vpc-connector=projects/${PROJECT_ID}/locations/${REGION}/connectors/${VPC_CONNECTOR_NAME} \
    --vpc-egress=private-ranges-only"
  
  # Check if Redis instance exists
  if gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} > /dev/null 2>&1; then
    REDIS_HOST=$(gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} --format='get(host)')
    REDIS_PORT=$(gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} --format='get(port)')
    
    echo -e "${GREEN}✅ Found Redis instance: ${REDIS_INSTANCE_NAME} (${REDIS_HOST}:${REDIS_PORT})${NC}"
    
    ENV_VARS="${ENV_VARS},REDIS_URL=redis://${REDIS_HOST}:${REDIS_PORT}/0"
    
    # Add Redis password from Secret Manager if exists
    if gcloud secrets describe a2a-redis-password > /dev/null 2>&1; then
      echo -e "${GREEN}✅ Found Redis password in Secret Manager${NC}"
      DEPLOY_CMD="$DEPLOY_CMD \
        --set-secrets=REDIS_PASSWORD=a2a-redis-password:latest"
    fi
  else
    echo -e "${YELLOW}⚠️  Redis instance '${REDIS_INSTANCE_NAME}' not found. Using default.${NC}"
  fi
else
  echo -e "${YELLOW}⚠️  VPC Connector '${VPC_CONNECTOR_NAME}' not found. Skipping Redis config.${NC}"
fi

# Add RAG Corpus Name from Secret Manager
if gcloud secrets describe rag-corpus-name > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found rag-corpus-name in Secret Manager${NC}"
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=RAG_CORPUS_NAME=rag-corpus-name:latest"
else
  echo -e "${YELLOW}⚠️  rag-corpus-name secret not found${NC}"
fi

# Add Service Account JSON from Secret Manager (for Domain-Wide Delegation)
if gcloud secrets describe a2a-service-account > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found a2a-service-account in Secret Manager${NC}"
  # Mount secret as file and set SERVICE_ACCOUNT_FILE env var
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=/secrets/service-account.json=a2a-service-account:latest"
  ENV_VARS="${ENV_VARS},SERVICE_ACCOUNT_FILE=/secrets/service-account.json"
else
  echo -e "${YELLOW}⚠️  a2a-service-account secret not found. SERVICE_ACCOUNT_FILE will not be set.${NC}"
fi

# Add all env vars at once (MUST be after all ENV_VARS additions)
DEPLOY_CMD="$DEPLOY_CMD --set-env-vars=\"${ENV_VARS}\""

# Deploy to Cloud Run
echo ""
echo -e "${YELLOW}🌐 Deploying to Cloud Run...${NC}"
eval $DEPLOY_CMD

# Get the service URL
SERVICE_URL=$(gcloud run services describe ${SERVICE_NAME} \
  --project=${PROJECT_ID} \
  --region=${REGION} \
  --format='value(status.url)')

echo -e "${GREEN}✅ Deployment complete!${NC}"
echo -e "${BLUE}🔗 Service URL: ${SERVICE_URL}${NC}"
echo -e "${BLUE}🔗 Agent Card: ${SERVICE_URL}/a2a/${SERVICE_NAME}/.well-known/agent.json${NC}"

# Update APP_URL environment variable with the actual service URL
echo ""
echo -e "${YELLOW}🔄 Updating APP_URL environment variable...${NC}"
gcloud run services update ${SERVICE_NAME} \
  --project=${PROJECT_ID} \
  --region=${REGION} \
  --update-env-vars="APP_URL=${SERVICE_URL}"

echo -e "${GREEN}✅ All done!${NC}"

