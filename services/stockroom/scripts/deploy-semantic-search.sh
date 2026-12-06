#!/bin/bash
# Automated deployment script for Stockroom semantic search (Step 8)
# Date: 2026-12-06

set -e  # Exit on error

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}=== Stockroom Semantic Search Deployment ===${NC}"
echo "Date: $(date)"
echo ""

# Change to stockroom directory
cd "$(dirname "$0")"
STOCKROOM_DIR="/mnt/workingdir/piaic_projects/claw/services/stockroom"
cd "$STOCKROOM_DIR" || exit 1

echo -e "${YELLOW}Step 1: Install dependencies${NC}"
npm install
echo -e "${GREEN}✓ Dependencies installed${NC}"
echo ""

echo -e "${YELLOW}Step 2: Type checking${NC}"
npx tsc --noEmit
if [ $? -eq 0 ]; then
    echo -e "${GREEN}✓ Type check passed${NC}"
else
    echo -e "${RED}✗ Type check failed${NC}"
    exit 1
fi
echo ""

echo -e "${YELLOW}Step 3: Running tests${NC}"
npm test
if [ $? -eq 0 ]; then
    echo -e "${GREEN}✓ All tests passed${NC}"
else
    echo -e "${RED}✗ Tests failed${NC}"
    exit 1
fi
echo ""

echo -e "${YELLOW}Step 4: Generate Wrangler types${NC}"
npx wrangler types
echo -e "${GREEN}✓ Types generated${NC}"
echo ""

echo -e "${YELLOW}Step 5: Check Wrangler configuration${NC}"
if grep -q "REPLACE_WITH_HYPERDRIVE_ID" wrangler.jsonc; then
    echo -e "${RED}⚠ WARNING: Hyperdrive ID not configured yet${NC}"
    echo "Run: npx wrangler hyperdrive create stockroom-neon --connection-string=..."
    echo "Then update wrangler.jsonc with the returned ID"
    echo ""
    echo "Continuing without Hyperdrive (will use CLAW adapter only)..."
else
    echo -e "${GREEN}✓ Hyperdrive configured${NC}"
fi
echo ""

echo -e "${YELLOW}Step 6: Verify CLAW service availability${NC}"
CLAW_URL="https://c759c002278619.app.lhr.life"
if curl -s -f -m 5 "$CLAW_URL" > /dev/null 2>&1; then
    echo -e "${GREEN}✓ CLAW service is reachable${NC}"
else
    echo -e "${YELLOW}⚠ WARNING: CLAW service not reachable${NC}"
    echo "Semantic search will not work until CLAW is running"
    echo "Continue deployment? (y/n)"
    read -r response
    if [[ ! "$response" =~ ^[Yy]$ ]]; then
        echo "Deployment cancelled"
        exit 1
    fi
fi
echo ""

echo -e "${YELLOW}Step 7: Check if logged in to Wrangler${NC}"
if npx wrangler whoami > /dev/null 2>&1; then
    echo -e "${GREEN}✓ Logged in to Cloudflare${NC}"
else
    echo -e "${RED}✗ Not logged in to Cloudflare${NC}"
    echo "Run: npx wrangler login"
    exit 1
fi
echo ""

echo -e "${YELLOW}Step 8: Deploy to staging${NC}"
echo "Deploying to staging environment..."
npx wrangler deploy --env staging
if [ $? -eq 0 ]; then
    echo -e "${GREEN}✓ Deployed to staging${NC}"
    STAGING_URL="https://stockroom-sales-staging.meenathemes.workers.dev"
    echo "Staging URL: $STAGING_URL"
else
    echo -e "${RED}✗ Staging deployment failed${NC}"
    exit 1
fi
echo ""

echo -e "${YELLOW}Step 9: Verify staging deployment${NC}"
if curl -s -f "$STAGING_URL" > /dev/null 2>&1; then
    echo -e "${GREEN}✓ Staging service is responding${NC}"
else
    echo -e "${RED}✗ Staging service not responding${NC}"
    exit 1
fi
echo ""

echo -e "${YELLOW}Step 10: Deploy to production?${NC}"
echo "Staging deployment successful. Deploy to production? (y/n)"
read -r response
if [[ "$response" =~ ^[Yy]$ ]]; then
    echo "Deploying to production..."
    npx wrangler deploy
    if [ $? -eq 0 ]; then
        echo -e "${GREEN}✓ Deployed to production${NC}"
        PROD_URL="https://stockroom-sales.meenathemes.workers.dev"
        echo "Production URL: $PROD_URL"
        echo ""
        echo -e "${GREEN}=== Deployment Complete ===${NC}"
        echo "Semantic search tools are now available:"
        echo "  - ingest_documents"
        echo "  - semantic_search"
        echo "  - list_knowledge_documents"
        echo ""
        echo "Test in Claude/ChatGPT with:"
        echo '  "List the available tools"'
        echo '  "What tools can search documents?"'
    else
        echo -e "${RED}✗ Production deployment failed${NC}"
        exit 1
    fi
else
    echo "Production deployment skipped"
    echo -e "${GREEN}Staging deployment complete${NC}"
fi

echo ""
echo -e "${GREEN}=== Next Steps ===${NC}"
echo "1. Enable pgvector on Neon database"
echo "   psql \$DB_URL -c 'CREATE EXTENSION IF NOT EXISTS vector;'"
echo ""
echo "2. Run database migration"
echo "   psql \$DB_URL < migrations/0002_pgvector_semantic_search.sql"
echo ""
echo "3. Create Hyperdrive config (if not done)"
echo "   npx wrangler hyperdrive create stockroom-neon --connection-string=..."
echo ""
echo "4. Test semantic search in Claude/ChatGPT"
echo "   Upload a document → ingest → search"
echo ""
echo "5. Monitor logs"
echo "   npx wrangler tail"
