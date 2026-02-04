#!/bin/bash

# Enhanced Cloud Run deployment script for mail-agent
# This script handles deployment with Artifact Registry

set -e

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration - UPDATE THESE VALUES
PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-agent-build-challenge}"
SERVICE_NAME="mail-agent"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
# Use Artifact Registry instead of GCR
ARTIFACT_REGISTRY_REPO="mail-agent"
IMAGE_NAME="${REGION}-docker.pkg.dev/${PROJECT_ID}/${ARTIFACT_REGISTRY_REPO}/${SERVICE_NAME}"

# Service Account
SERVICE_ACCOUNT_NAME="abc-sa"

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
  echo -e "${RED}❌ Docker push failed!${NC}"
  echo -e "${YELLOW}💡 Tip: Make sure the Artifact Registry repository exists:${NC}"
  echo -e "${YELLOW}   gcloud artifacts repositories create ${ARTIFACT_REGISTRY_REPO} --repository-format=docker --location=${REGION} --project=${PROJECT_ID}${NC}"
  exit 1
fi
echo -e "${GREEN}✅ Image pushed successfully${NC}"

# Deploy to Cloud Run
echo ""
echo -e "${YELLOW}🌐 Deploying to Cloud Run...${NC}"

# Build deploy command with secrets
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
  --service-account=\"${SERVICE_ACCOUNT_NAME}@${PROJECT_ID}.iam.gserviceaccount.com\""

# Build environment variables
ENV_VARS="AGENT_VERSION=0.1.0,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=${REGION},GOOGLE_GENAI_USE_VERTEXAI=true"

# Add Service Account JSON from Secret Manager (for Domain-Wide Delegation)
if gcloud secrets describe a2a-service-account > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found a2a-service-account in Secret Manager${NC}"
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=/secrets/service-account.json=a2a-service-account:latest"
  ENV_VARS="${ENV_VARS},SERVICE_ACCOUNT_FILE=/secrets/service-account.json"
else
  echo -e "${YELLOW}⚠️  a2a-service-account secret not found. SERVICE_ACCOUNT_FILE will not be set.${NC}"
fi

# Add SendGrid API Key from Secret Manager
if gcloud secrets describe abc_sendgrid_api > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found abc_sendgrid_api in Secret Manager${NC}"
  DEPLOY_CMD="$DEPLOY_CMD --set-secrets=SENDGRID_API_KEY=abc_sendgrid_api:latest"
else
  echo -e "${YELLOW}⚠️  abc_sendgrid_api secret not found.${NC}"
fi

# Add env vars
DEPLOY_CMD="$DEPLOY_CMD --set-env-vars=\"${ENV_VARS}\""

# Execute deploy
eval $DEPLOY_CMD

# -------------------------------------------------------------------------
# REDIS CONFIGURATION (GCP Memorystore)
# -------------------------------------------------------------------------
echo ""
echo -e "${YELLOW}🔍 Checking Redis configuration...${NC}"

# Use shared Redis instance name (can be overridden with env var)
REDIS_INSTANCE_NAME="${REDIS_INSTANCE_NAME:-a2a-session-redis}"
VPC_CONNECTOR_NAME="redis-connector"

# Check if VPC Connector exists
if gcloud compute networks vpc-access connectors describe ${VPC_CONNECTOR_NAME} --region=${REGION} > /dev/null 2>&1; then
  echo -e "${GREEN}✅ Found VPC Connector: ${VPC_CONNECTOR_NAME}${NC}"
  
  # Check if Redis instance exists
  if gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} > /dev/null 2>&1; then
    REDIS_HOST=$(gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} --format='get(host)')
    REDIS_PORT=$(gcloud redis instances describe ${REDIS_INSTANCE_NAME} --region=${REGION} --format='get(port)')
    
    echo -e "${GREEN}✅ Found Redis instance: ${REDIS_INSTANCE_NAME} (${REDIS_HOST}:${REDIS_PORT})${NC}"
    
    # Build update command
    UPDATE_CMD="gcloud run services update ${SERVICE_NAME} \
      --project=${PROJECT_ID} \
      --region=${REGION} \
      --vpc-connector=projects/${PROJECT_ID}/locations/${REGION}/connectors/${VPC_CONNECTOR_NAME} \
      --vpc-egress=private-ranges-only \
      --update-env-vars=\"REDIS_URL=redis://${REDIS_HOST}:${REDIS_PORT}/0\""
    
    # Add Redis password from Secret Manager if exists
    if gcloud secrets describe a2a-redis-password > /dev/null 2>&1; then
      echo -e "${GREEN}✅ Found Redis password in Secret Manager${NC}"
      UPDATE_CMD="$UPDATE_CMD \
        --update-secrets=REDIS_PASSWORD=a2a-redis-password:latest"
    fi
    
    echo -e "${YELLOW}🔄 Updating Cloud Run with Redis configuration...${NC}"
    eval $UPDATE_CMD
    echo -e "${GREEN}✅ Redis configuration updated${NC}"
  else
    echo -e "${YELLOW}⚠️  Redis instance '${REDIS_INSTANCE_NAME}' not found.${NC}"
    echo -e "${YELLOW}   Skipping Redis configuration. The agent will use local memory (not persistent).${NC}"
  fi
else
  echo -e "${YELLOW}⚠️  VPC Connector '${VPC_CONNECTOR_NAME}' not found.${NC}"
  echo -e "${YELLOW}   Skipping Redis configuration for Memorystore.${NC}"
fi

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

# Update APP_URL environment variable
echo ""
echo -e "${YELLOW}🔄 Updating APP_URL environment variable...${NC}"
gcloud run services update ${SERVICE_NAME} \
  --project=${PROJECT_ID} \
  --region=${REGION} \
  --update-env-vars="APP_URL=${SERVICE_URL}"

echo -e "${GREEN}✅ APP_URL updated${NC}"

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
echo -e "${BLUE}├─ Agent Card:${NC} ${SERVICE_URL}/a2a/${SERVICE_NAME}/.well-known/agent.json"
echo -e "${BLUE}└─ Health Check:${NC} ${SERVICE_URL}/"
echo ""

# Next steps
echo -e "${YELLOW}📝 Next Steps:${NC}"
echo ""
echo -e "1. ${YELLOW}Test the agent:${NC}"
echo -e "   curl ${SERVICE_URL}/"
echo ""
echo -e "2. ${YELLOW}View logs:${NC}"
echo -e "   gcloud run services logs tail ${SERVICE_NAME} --project=${PROJECT_ID} --region=${REGION}"
echo ""
echo -e "3. ${YELLOW}Update secrets (if needed):${NC}"
echo -e "   - GOOGLE_API_KEY"
echo -e "   - SERVICE_ACCOUNT_FILE (base64 encoded JSON)"
echo ""
echo -e "${GREEN}✅ All done!${NC}"
