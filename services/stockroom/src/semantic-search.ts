/**
 * Semantic search tools for Stockroom MCP server
 * Leverages CLAW Python's pgvector implementation via REST adapter
 */

import * as z from "zod/v4";
import { clawRagIngest, clawRagSearch, clawRagDocuments, formatSearchResults, type ClawRestConfig } from "./lib/claw-adapter";
import type { Identity, AppEnv } from "./types";

// Tool schemas
const ingestDocumentSchema = {
  type: "object" as const,
  properties: {
    path: {
      type: "string",
      description: "File or folder path to ingest (relative to company workspace)",
    },
    recursive: {
      type: "boolean",
      description: "Recursively ingest files from subdirectories (default: true)",
      default: true,
    },
  },
  required: ["path"],
};

const semanticSearchSchema = {
  type: "object" as const,
  properties: {
    query: {
      type: "string",
      description: "Natural language search query",
    },
    limit: {
      type: "integer",
      description: "Maximum number of results to return (default: 5)",
      default: 5,
      minimum: 1,
      maximum: 20,
    },
    minScore: {
      type: "number",
      description: "Minimum similarity score (0.0 to 1.0, default: 0.7)",
      default: 0.7,
      minimum: 0.0,
      maximum: 1.0,
    },
  },
  required: ["query"],
};

const listDocumentsSchema = {
  type: "object" as const,
  properties: {},
  required: [],
};

// Zod validators
const ingestDocumentValidator = z.object({
  path: z.string().min(1),
  recursive: z.boolean().optional().default(true),
});

const semanticSearchValidator = z.object({
  query: z.string().min(1),
  limit: z.number().int().min(1).max(20).optional().default(5),
  minScore: z.number().min(0).max(1).optional().default(0.7),
});

const listDocumentsValidator = z.object({});

/**
 * Get CLAW REST config from environment
 */
function getClawConfig(env: AppEnv): ClawRestConfig | null {
  const baseUrl = env.CLAW_STOCKROOM_URL;
  const internalKey = env.CLAW_STOCKROOM_INTERNAL_KEY;
  const timeout = env.CLAW_STOCKROOM_TIMEOUT || 30;

  if (!baseUrl || !internalKey) {
    return null;
  }

  return { baseUrl, internalKey, timeout };
}

/**
 * Tool: ingest_documents
 * Ingest documents into the vector knowledge base for semantic search
 */
export async function toolIngestDocuments(
  env: AppEnv,
  identity: Identity,
  args: unknown
): Promise<{ ok: boolean; output: string; data?: Record<string, unknown> }> {
  const config = getClawConfig(env);
  if (!config) {
    return {
      ok: false,
      output: "Semantic search is not configured. CLAW_STOCKROOM_URL and CLAW_STOCKROOM_INTERNAL_KEY are required.",
    };
  }

  const validated = ingestDocumentValidator.parse(args);

  const result = await clawRagIngest(config, {
    path: validated.path,
    recursive: validated.recursive,
    companyId: identity.companyId,
    userId: identity.userId,
  });

  return result;
}

/**
 * Tool: semantic_search
 * Search the vector knowledge base using natural language queries
 */
export async function toolSemanticSearch(
  env: AppEnv,
  identity: Identity,
  args: unknown
): Promise<{ ok: boolean; output: string; data?: Record<string, unknown> }> {
  const config = getClawConfig(env);
  if (!config) {
    return {
      ok: false,
      output: "Semantic search is not configured. CLAW_STOCKROOM_URL and CLAW_STOCKROOM_INTERNAL_KEY are required.",
    };
  }

  const validated = semanticSearchValidator.parse(args);

  const result = await clawRagSearch(config, {
    query: validated.query,
    limit: validated.limit,
    minScore: validated.minScore,
    companyId: identity.companyId,
    userId: identity.userId,
  });

  const formatted = formatSearchResults(result);
  
  return {
    ok: result.ok,
    output: formatted.text,
    data: formatted.structured,
  };
}

/**
 * Tool: list_knowledge_documents
 * List all documents in the vector knowledge base
 */
export async function toolListKnowledgeDocuments(
  env: AppEnv,
  identity: Identity,
  args: unknown
): Promise<{ ok: boolean; output: string; data?: Record<string, unknown> }> {
  const config = getClawConfig(env);
  if (!config) {
    return {
      ok: false,
      output: "Semantic search is not configured. CLAW_STOCKROOM_URL and CLAW_STOCKROOM_INTERNAL_KEY are required.",
    };
  }

  listDocumentsValidator.parse(args);

  const result = await clawRagDocuments(config, {
    companyId: identity.companyId,
    userId: identity.userId,
  });

  return result;
}

// Export tool definitions for registration
export const SEMANTIC_SEARCH_TOOLS = [
  {
    name: "ingest_documents",
    description: "Ingest documents into the vector knowledge base. Files are chunked, embedded, and stored in pgvector for semantic search. Supports text files, PDFs, CSVs, and more.",
    inputSchema: ingestDocumentSchema,
    annotations: {
      openWorldHint: false,
    },
  },
  {
    name: "semantic_search",
    description: "Search the vector knowledge base using natural language. Returns relevant document chunks ranked by semantic similarity. Use this to find information in previously ingested documents.",
    inputSchema: semanticSearchSchema,
    annotations: {
      readOnlyHint: true,
      openWorldHint: false,
    },
  },
  {
    name: "list_knowledge_documents",
    description: "List all documents in the company's vector knowledge base, showing what has been ingested and is available for semantic search.",
    inputSchema: listDocumentsSchema,
    annotations: {
      readOnlyHint: true,
      openWorldHint: false,
    },
  },
];

// Export handlers map
export const SEMANTIC_SEARCH_HANDLERS = {
  ingest_documents: toolIngestDocuments,
  semantic_search: toolSemanticSearch,
  list_knowledge_documents: toolListKnowledgeDocuments,
};
