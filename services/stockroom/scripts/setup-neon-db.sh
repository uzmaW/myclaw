#!/bin/bash
# Setup Neon PostgreSQL database with pgvector for semantic search
# Date: 2026-12-06

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

echo -e "${GREEN}=== Neon PostgreSQL Setup for Semantic Search ===${NC}"
echo ""

# Check if DB_URL is set
if [ -z "$DB_URL" ]; then
    echo -e "${YELLOW}DB_URL not set in environment${NC}"
    echo "Reading from /mnt/workingdir/piaic_projects/claw/.env"
    
    # Source the .env file
    if [ -f "/mnt/workingdir/piaic_projects/claw/.env" ]; then
        export $(grep "^DB_URL=" /mnt/workingdir/piaic_projects/claw/.env | xargs)
        export $(grep "^DB_USERNAME=" /mnt/workingdir/piaic_projects/claw/.env | xargs)
        export $(grep "^DB_PASSWORD=" /mnt/workingdir/piaic_projects/claw/.env | xargs)
        
        if [ -n "$DB_URL" ]; then
            echo -e "${GREEN}✓ Database credentials loaded from .env${NC}"
        else
            echo -e "${RED}✗ DB_URL not found in .env${NC}"
            exit 1
        fi
    else
        echo -e "${RED}✗ .env file not found${NC}"
        exit 1
    fi
fi

echo ""
echo "Database: $(echo $DB_URL | sed 's/:[^@]*@/:***@/')"
echo ""

# Check if psql is installed
if ! command -v psql &> /dev/null; then
    echo -e "${RED}✗ psql not found${NC}"
    echo "Install PostgreSQL client: sudo apt-get install postgresql-client"
    exit 1
fi

echo -e "${YELLOW}Step 1: Test database connection${NC}"
if psql "$DB_URL" -c "SELECT version();" > /dev/null 2>&1; then
    echo -e "${GREEN}✓ Connected to database${NC}"
else
    echo -e "${RED}✗ Cannot connect to database${NC}"
    echo "Check your DB_URL and network connectivity"
    exit 1
fi

echo ""
echo -e "${YELLOW}Step 2: Enable pgvector extension${NC}"
psql "$DB_URL" -c "CREATE EXTENSION IF NOT EXISTS vector;" 2>&1 | grep -v "already exists" || true

# Verify extension
VECTOR_VERSION=$(psql "$DB_URL" -t -c "SELECT extversion FROM pg_extension WHERE extname = 'vector';")
if [ -n "$VECTOR_VERSION" ]; then
    echo -e "${GREEN}✓ pgvector extension enabled (version: $VECTOR_VERSION)${NC}"
else
    echo -e "${RED}✗ pgvector extension not available${NC}"
    echo "Contact Neon support to enable pgvector on your database"
    exit 1
fi

echo ""
echo -e "${YELLOW}Step 3: Check if migration already applied${NC}"
TABLE_EXISTS=$(psql "$DB_URL" -t -c "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'documents';")
if [ "$TABLE_EXISTS" -gt 0 ]; then
    echo -e "${YELLOW}⚠ Tables already exist${NC}"
    echo "Skip migration? (y/n)"
    read -r response
    if [[ "$response" =~ ^[Yy]$ ]]; then
        echo "Skipping migration"
    else
        echo "Applying migration..."
        psql "$DB_URL" < /mnt/workingdir/piaic_projects/claw/services/stockroom/migrations/0002_pgvector_semantic_search.sql
        echo -e "${GREEN}✓ Migration applied${NC}"
    fi
else
    echo "Applying migration..."
    psql "$DB_URL" < /mnt/workingdir/piaic_projects/claw/services/stockroom/migrations/0002_pgvector_semantic_search.sql
    echo -e "${GREEN}✓ Migration applied${NC}"
fi

echo ""
echo -e "${YELLOW}Step 4: Verify tables${NC}"
TABLES=$(psql "$DB_URL" -t -c "
    SELECT table_name 
    FROM information_schema.tables 
    WHERE table_name IN ('documents', 'document_chunks', 'search_queries', 'document_feedback')
    ORDER BY table_name;
")
echo "Tables created:"
echo "$TABLES" | while read -r table; do
    if [ -n "$table" ]; then
        echo -e "  ${GREEN}✓${NC} $table"
    fi
done

echo ""
echo -e "${YELLOW}Step 5: Verify indexes${NC}"
INDEXES=$(psql "$DB_URL" -t -c "
    SELECT indexname 
    FROM pg_indexes 
    WHERE indexname LIKE '%embedding%' OR indexname LIKE '%document%'
    ORDER BY indexname;
")
echo "Indexes created:"
echo "$INDEXES" | while read -r index; do
    if [ -n "$index" ]; then
        echo -e "  ${GREEN}✓${NC} $index"
    fi
done

echo ""
echo -e "${YELLOW}Step 6: Check storage size${NC}"
psql "$DB_URL" -c "
    SELECT 
        schemaname,
        tablename,
        pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename)) AS size
    FROM pg_tables
    WHERE tablename IN ('documents', 'document_chunks', 'search_queries', 'document_feedback')
    ORDER BY tablename;
"

echo ""
echo -e "${GREEN}=== Database Setup Complete ===${NC}"
echo ""
echo "Next steps:"
echo "1. Create Hyperdrive config for connection pooling"
echo "   npx wrangler hyperdrive create stockroom-neon \\"
echo "     --connection-string=\"$DB_URL\""
echo ""
echo "2. Update wrangler.jsonc with Hyperdrive ID"
echo ""
echo "3. Deploy Stockroom with semantic search"
echo "   cd services/stockroom && ./scripts/deploy-semantic-search.sh"
echo ""
echo "Test queries:"
echo "  psql \$DB_URL -c \"SELECT COUNT(*) FROM documents;\""
echo "  psql \$DB_URL -c \"SELECT COUNT(*) FROM document_chunks;\""
