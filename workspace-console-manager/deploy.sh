#!/bin/bash

# Enhanced Cloud Run deployment script for workspace-console-manager
# This script handles deployment with Secret Manager integration

set -e

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration - UPDATE THESE VALUES
PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-agent-build-challenge}"
SERVICE_NAME="workspace-console-manager"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
# Use Artifact Registry instead of GCR
ARTIFACT_REGISTRY_REPO="workspace-console-manager"
IMAGE_NAME="${REGION}-docker.pkg.dev/${PROJECT_ID}/${ARTIFACT_REGISTRY_REPO}/${SERVICE_NAME}"

# Optional: Use Secret Manager (recommended for production)
USE_SECRETS="${USE_SECRETS:-false}"

echo -e "${BLUE}🚀 Deploying ${SERVICE_NAME} to Cloud Run...${NC}"
echo -e "${BLUE}📍 Project: ${PROJECT_ID}${NC}"
echo -e "${BLUE}📍 Region: ${REGION}${NC}"
echo ""

# Check if user is authenticated
echo -e "${YELLOW}🔍 Checking gcloud authentication...${NC}"
if ! gcloud auth list --filter=status:ACTIVE --format="value(account)" > /dev/null 2>&1; then
  echo -e "${RED}❌ Not authenticated. Please run: gcloud auth login${NC}"
  exit 1
fi
echo -e "${GREEN}✅ Authenticated${NC}"

# Set the project
echo -e "${YELLOW}🔧 Setting project to ${PROJECT_ID}...${NC}"
gcloud config set project ${PROJECT_ID}

# Check if Docker is running
echo ""
echo -e "${YELLOW}🐳 Checking Docker...${NC}"
if ! docker info > /dev/null 2>&1; then
  echo -e "${RED}❌ Docker is not running. Please start Docker Desktop.${NC}"
  exit 1
fi
echo -e "${GREEN}✅ Docker is running${NC}"

# Configure Docker to use gcloud as a credential helper for Artifact Registry
echo ""
echo -e "${YELLOW}🔐 Configuring Docker authentication for Artifact Registry...${NC}"
gcloud auth configure-docker ${REGION}-docker.pkg.dev --quiet

# Copy shared module for Docker build
echo ""
echo -e "${YELLOW}📁 Copying shared module...${NC}"
rm -rf ./shared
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

# Push the image to GCR
echo ""
echo -e "${YELLOW}⬆️  Pushing image to Google Container Registry...${NC}"
docker push ${IMAGE_NAME}

if [ $? -ne 0 ]; then
  echo -e "${RED}❌ Docker push failed!${NC}"
  echo -e "${YELLOW}💡 Tip: Make sure the Artifact Registry repository exists:${NC}"
  echo -e "${YELLOW}   gcloud artifacts repositories create ${ARTIFACT_REGISTRY_REPO} --repository-format=docker --location=${REGION} --project=${PROJECT_ID}${NC}"
  exit 1
fi
echo -e "${GREEN}✅ Image pushed successfully${NC}"

# Prepare deployment command (base)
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
  --min-instances=0 \
  --service-account=\"${SERVICE_NAME}@${PROJECT_ID}.iam.gserviceaccount.com\""

# Accumulate environment variables
# Include Vertex AI configuration for Google ADK (Gemini models)
ENV_VARS="AGENT_VERSION=0.1.0,ALLOWED_ORIGINS=*"
ENV_VARS="${ENV_VARS},GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"
ENV_VARS="${ENV_VARS},GOOGLE_CLOUD_LOCATION=${REGION}"
ENV_VARS="${ENV_VARS},GOOGLE_GENAI_USE_VERTEXAI=true"

# Remote agent card URLs (Cloud Run URLs) - detect dynamically
echo ""
echo -e "${YELLOW}🔍 Detecting remote agent URLs...${NC}"

# Get Cloud Run service URLs
MAIL_AGENT_SERVICE_URL=$(gcloud run services describe mail-agent --project=${PROJECT_ID} --region=${REGION} --format='get(status.url)' 2>/dev/null)
USER_AGENT_SERVICE_URL=$(gcloud run services describe user-agent --project=${PROJECT_ID} --region=${REGION} --format='get(status.url)' 2>/dev/null)
DRIVE_AGENT_SERVICE_URL=$(gcloud run services describe drive-agent --project=${PROJECT_ID} --region=${REGION} --format='get(status.url)' 2>/dev/null)

if [ -n "$MAIL_AGENT_SERVICE_URL" ]; then
  echo -e "${GREEN}✅ Found mail-agent: ${MAIL_AGENT_SERVICE_URL}${NC}"
  ENV_VARS="${ENV_VARS},MAIL_AGENT_CARD_URL=${MAIL_AGENT_SERVICE_URL}/a2a/app/.well-known/agent-card.json"
else
  echo -e "${YELLOW}⚠️  mail-agent not deployed yet${NC}"
fi

if [ -n "$USER_AGENT_SERVICE_URL" ]; then
  echo -e "${GREEN}✅ Found user-agent: ${USER_AGENT_SERVICE_URL}${NC}"
  ENV_VARS="${ENV_VARS},USER_AGENT_CARD_URL=${USER_AGENT_SERVICE_URL}/a2a/app/.well-known/agent-card.json"
else
  echo -e "${YELLOW}⚠️  user-agent not deployed yet${NC}"
fi

if [ -n "$DRIVE_AGENT_SERVICE_URL" ]; then
  echo -e "${GREEN}✅ Found drive-agent: ${DRIVE_AGENT_SERVICE_URL}${NC}"
  ENV_VARS="${ENV_VARS},DRIVE_AGENT_CARD_URL=${DRIVE_AGENT_SERVICE_URL}/a2a/app/.well-known/agent-card.json"
else
  echo -e "${YELLOW}⚠️  drive-agent not deployed yet${NC}"
fi

# =============================================================================
# REDIS CONFIGURATION (GCP Memorystore)
# =============================================================================
echo ""
echo -e "${YELLOW}🔍 Checking Redis configuration...${NC}"

# VPC Connector for Memorystore access
VPC_CONNECTOR_NAME="redis-connector"
REDIS_INSTANCE_NAME="${REDIS_INSTANCE_NAME:-a2a-session-redis}"

# Check if VPC Connector exists
if gcloud compute networks vpc-access connectors describe ${VPC_CONNECTOR_NAME} --region=${REGION} > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found VPC Connector: ${VPC_CONNECTOR_NAME}${NC}"
  
  # Add VPC Connector to deployment
  DEPLOY_CMD="$DEPLOY_CMD \
    --vpc-connector=projects/${PROJECT_ID}/locations/${REGION}/connectors/${VPC_CONNECTOR_NAME} \
    --vpc-egress=private-ranges-only"
  
  # Check if Redis instance exists and get its IP
  if gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} > /dev/null 2>&1; then
    REDIS_HOST=$(gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} --format='get(host)')
    REDIS_PORT=$(gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} --format='get(port)')
    
    echo -e "${GREEN}✅ Found Redis instance: ${REDIS_INSTANCE_NAME} (${REDIS_HOST}:${REDIS_PORT})${NC}"
    
    # Add Redis URL to environment variables
    ENV_VARS="${ENV_VARS},REDIS_URL=redis://${REDIS_HOST}:${REDIS_PORT}/0"
    
    # Add Redis password from Secret Manager if exists
    if gcloud secrets describe a2a-redis-password > /dev/null 2>&1; then
      echo -e "${GREEN}✅ Found Redis password in Secret Manager${NC}"
      DEPLOY_CMD="$DEPLOY_CMD \
        --set-secrets=REDIS_PASSWORD=a2a-redis-password:latest"
    fi
  else
    echo -e "${YELLOW}⚠️  Redis instance '${REDIS_INSTANCE_NAME}' not found.${NC}"
    echo -e "${YELLOW}   Will use default Redis URL (localhost).${NC}"
  fi
else
  echo -e "${YELLOW}⚠️  VPC Connector '${VPC_CONNECTOR_NAME}' not found.${NC}"
  echo -e "${YELLOW}   Skipping Redis configuration for Memorystore.${NC}"
fi

# Add all env vars at once
DEPLOY_CMD="$DEPLOY_CMD --set-env-vars=\"${ENV_VARS}\""

# =============================================================================
# RAG CONFIGURATION (Planner RAG Corpus)
# =============================================================================
echo ""
echo -e "${YELLOW}🔍 Checking Planner RAG configuration...${NC}"

# Add Planner RAG Corpus Name from Secret Manager
if gcloud secrets describe planner-rag-corpus-name > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found planner-rag-corpus-name in Secret Manager${NC}"
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=PLANNER_RAG_CORPUS_NAME=planner-rag-corpus-name:latest"
else
  echo -e "${YELLOW}⚠️  planner-rag-corpus-name secret not found${NC}"
  echo -e "${YELLOW}   To enable RAG, run build_rag.py and create the secret:${NC}"
  echo -e "${YELLOW}   gcloud secrets create planner-rag-corpus-name --replication-policy=automatic${NC}"
  echo -e "${YELLOW}   echo -n 'YOUR_CORPUS_NAME' | gcloud secrets versions add planner-rag-corpus-name --data-file=-${NC}"
fi

# Add OAuth secrets from Secret Manager
echo -e "${YELLOW}🔐 Configuring OAuth secrets from Secret Manager...${NC}"
if gcloud secrets describe GOOGLE_CLIENT_ID > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found GOOGLE_CLIENT_ID in Secret Manager${NC}"
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=GOOGLE_CLIENT_ID=GOOGLE_CLIENT_ID:latest"
else
  echo -e "${YELLOW}⚠️  GOOGLE_CLIENT_ID secret not found${NC}"
fi

if gcloud secrets describe GOOGLE_CLIENT_SECRET > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found GOOGLE_CLIENT_SECRET in Secret Manager${NC}"
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=GOOGLE_CLIENT_SECRET=GOOGLE_CLIENT_SECRET:latest"
else
  echo -e "${YELLOW}⚠️  GOOGLE_CLIENT_SECRET secret not found${NC}"
fi

if gcloud secrets describe SESSION_SECRET_KEY > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found SESSION_SECRET_KEY in Secret Manager${NC}"
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=SESSION_SECRET_KEY=SESSION_SECRET_KEY:latest"
else
  echo -e "${YELLOW}⚠️  SESSION_SECRET_KEY secret not found${NC}"
fi


# Deploy to Cloud Run
echo ""
echo -e "${YELLOW}🌐 Deploying to Cloud Run...${NC}"
eval $DEPLOY_CMD

if [ $? -ne 0 ]; then
  echo -e "${RED}❌ Deployment failed!${NC}"
  exit 1
fi
echo -e "${GREEN}✅ Deployment successful${NC}"

# Get the service URL
echo ""
echo -e "${YELLOW}🔍 Getting service URL...${NC}"
SERVICE_URL=$(gcloud run services describe ${SERVICE_NAME} \
  --project=${PROJECT_ID} \
  --region=${REGION} \
  --format='value(status.url)')

if [ -z "$SERVICE_URL" ]; then
  echo -e "${RED}❌ Failed to get service URL${NC}"
  exit 1
fi

echo -e "${GREEN}✅ Service URL: ${SERVICE_URL}${NC}"

# Update environment variables (APP_URL, CLIENT_URL, ALLOWED_ORIGINS)
echo ""
echo -e "${YELLOW}🔄 Updating environment variables...${NC}"

# Client URL (production)
CLIENT_URL="https://abc-client-970386295525.us-central1.run.app"

# Update with --update-env-vars to ADD variables without removing existing ones
# Use caret (^) as separator to handle URLs with special characters
gcloud run services update ${SERVICE_NAME} \
  --project=${PROJECT_ID} \
  --region=${REGION} \
  --update-env-vars=^@^APP_URL=${SERVICE_URL}@CLIENT_URL=${CLIENT_URL}@ALLOWED_ORIGINS=https://abc-client-r2juuupklq-uc.a.run.app,https://abc-client-970386295525.us-central1.run.app

echo -e "${GREEN}✅ Environment variables updated${NC}"

# Display deployment information
echo ""
echo -e "${GREEN}╔════════════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║               🎉 DEPLOYMENT SUCCESSFUL! 🎉                     ║${NC}"
echo -e "${GREEN}╚════════════════════════════════════════════════════════════════╝${NC}"
echo ""
echo -e "${BLUE}📋 Deployment Information:${NC}"
echo -e "${BLUE}├─ Service Name:${NC} ${SERVICE_NAME}"
echo -e "${BLUE}├─ Project ID:${NC} ${PROJECT_ID}"
echo -e "${BLUE}├─ Region:${NC} ${REGION}"
echo -e "${BLUE}└─ Service URL:${NC} ${SERVICE_URL}"
echo ""
echo -e "${BLUE}🔗 Important URLs:${NC}"
echo -e "${BLUE}├─ Agent Card:${NC} ${SERVICE_URL}/a2a/app/.well-known/agent-card.json"
echo -e "${BLUE}└─ Health Check:${NC} ${SERVICE_URL}/"
echo ""

# Next steps
echo -e "${YELLOW}📝 Next Steps:${NC}"
echo ""
echo -e "1. ${YELLOW}Update OAuth Redirect URI in Google Cloud Console:${NC}"
echo -e "   ${SERVICE_URL}/auth/callback"
echo ""
echo -e "2. ${YELLOW}Update CORS settings (if needed):${NC}"
echo -e "   gcloud run services update ${SERVICE_NAME} \\"
echo -e "     --project=${PROJECT_ID} \\"
echo -e "     --region=${REGION} \\"
echo -e "     --update-env-vars='ALLOWED_ORIGINS=https://your-frontend-domain.com'"
echo ""
echo -e "3. ${YELLOW}Set up secrets (if not using Secret Manager):${NC}"
echo -e "   gcloud run services update ${SERVICE_NAME} \\"
echo -e "     --project=${PROJECT_ID} \\"
echo -e "     --region=${REGION} \\"
echo -e "     --update-env-vars='GOOGLE_CLIENT_ID=your-client-id,GOOGLE_CLIENT_SECRET=your-secret'"
echo ""
echo -e "4. ${YELLOW}View logs:${NC}"
echo -e "   gcloud run services logs tail ${SERVICE_NAME} --project=${PROJECT_ID} --region=${REGION}"
echo ""
echo -e "${GREEN}✅ All done!${NC}"
