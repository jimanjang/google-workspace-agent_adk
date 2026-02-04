#!/bin/bash

# Enhanced Cloud Run deployment script for client (React app)
# This script handles deployment with Artifact Registry

set -e

# Color codes for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration - UPDATE THESE VALUES
PROJECT_ID="${GCP_PROJECT_ID:-agent-build-challenge}"
SERVICE_NAME="abc-client"
REGION="${GCP_REGION:-us-central1}"
# Use Artifact Registry instead of GCR
ARTIFACT_REGISTRY_REPO="abc-client"
IMAGE_NAME="${REGION}-docker.pkg.dev/${PROJECT_ID}/${ARTIFACT_REGISTRY_REPO}/${SERVICE_NAME}"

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

# Backend URL for the client
BACKEND_URL="https://workspace-console-manager-970386295525.us-central1.run.app"

# Build the Docker image locally with backend URL
echo ""
echo -e "${YELLOW}📦 Building Docker image locally (for Cloud Run AMD64 platform)...${NC}"
echo -e "${BLUE}   Using backend URL: ${BACKEND_URL}${NC}"
docker build \
  --platform linux/amd64 \
  --build-arg VITE_AGENT_URL=${BACKEND_URL} \
  -t ${IMAGE_NAME} .

if [ $? -ne 0 ]; then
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
gcloud run deploy ${SERVICE_NAME} \
  --project=${PROJECT_ID} \
  --image=${IMAGE_NAME} \
  --platform=managed \
  --region=${REGION} \
  --allow-unauthenticated \
  --memory=512Mi \
  --cpu=1 \
  --timeout=300 \
  --max-instances=10 \
  --min-instances=0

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
echo -e "${BLUE}├─ Application:${NC} ${SERVICE_URL}"
echo -e "${BLUE}└─ Health Check:${NC} ${SERVICE_URL}/health"
echo ""

# Next steps
echo -e "${YELLOW}📝 Next Steps:${NC}"
echo ""
echo -e "1. ${YELLOW}Update backend CORS settings to allow this URL:${NC}"
echo -e "   gcloud run services update workspace-console-manager \\"
echo -e "     --project=${PROJECT_ID} \\"
echo -e "     --region=${REGION} \\"
echo -e "     --update-env-vars='ALLOWED_ORIGINS=${SERVICE_URL}'"
echo ""
echo -e "2. ${YELLOW}Test the application:${NC}"
echo -e "   Open ${SERVICE_URL} in your browser"
echo ""
echo -e "3. ${YELLOW}View logs:${NC}"
echo -e "   gcloud run services logs tail ${SERVICE_NAME} --project=${PROJECT_ID} --region=${REGION}"
echo ""
echo -e "${GREEN}✅ All done!${NC}"
