/**
 * Adapter to leverage CLAW Python's existing RAG tools via REST API
 * This avoids duplicating document ingestion and semantic search logic
 */

export interface ClawRestConfig {
  baseUrl: string;
  internalKey: string;
  timeout: number;
}

export interface RagIngestRequest {
  path: string;
  recursive?: boolean;
  companyId: string;
  userId: string;
}

export interface RagSearchRequest {
  query: string;
  limit?: number;
  minScore?: number;
  companyId: string;
  userId: string;
}

export interface RagSearchResult {
  ok: boolean;
  output: string;
  data?: {
    passages: Array<{
      path: string;
      chunk_index: number;
      content: string;
      score: number;
      metadata?: Record<string, unknown>;
    }>;
    abstained: boolean;
    best_score: number;
    min_score: number;
  };
}

export interface RagDocumentsRequest {
  companyId: string;
  userId: string;
}

export interface RagDocumentsResult {
  ok: boolean;
  output: string;
  data?: {
    documents: Array<{
      path: string;
      chunks: number;
      ingested_at: string;
      metadata?: Record<string, unknown>;
    }>;
    total: number;
  };
}

/**
 * Call CLAW Python's rag_ingest tool to ingest documents into pgvector
 */
export async function clawRagIngest(
  config: ClawRestConfig,
  request: RagIngestRequest
): Promise<{ ok: boolean; output: string; data?: Record<string, unknown> }> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), config.timeout * 1000);

  try {
    const response = await fetch(`${config.baseUrl}/api/tools/rag_ingest`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-stockroom-key": config.internalKey,
        "x-stockroom-company": request.companyId,
        "x-stockroom-user": request.userId,
      },
      body: JSON.stringify({
        path: request.path,
        recursive: request.recursive ?? true,
      }),
      signal: controller.signal,
    });

    clearTimeout(timeoutId);

    if (!response.ok) {
      const error = await response.text();
      return {
        ok: false,
        output: `CLAW ingestion failed: ${response.status} - ${error}`,
      };
    }

    return await response.json();
  } catch (error) {
    clearTimeout(timeoutId);
    if (error instanceof Error && error.name === "AbortError") {
      return {
        ok: false,
        output: `CLAW ingestion timeout after ${config.timeout}s`,
      };
    }
    return {
      ok: false,
      output: `CLAW ingestion error: ${error instanceof Error ? error.message : String(error)}`,
    };
  }
}

/**
 * Call CLAW Python's rag_search tool for semantic search
 */
export async function clawRagSearch(
  config: ClawRestConfig,
  request: RagSearchRequest
): Promise<RagSearchResult> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), config.timeout * 1000);

  try {
    const response = await fetch(`${config.baseUrl}/api/tools/rag_search`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-stockroom-key": config.internalKey,
        "x-stockroom-company": request.companyId,
        "x-stockroom-user": request.userId,
      },
      body: JSON.stringify({
        query: request.query,
        limit: request.limit ?? 5,
        min_score: request.minScore ?? 0.7,
      }),
      signal: controller.signal,
    });

    clearTimeout(timeoutId);

    if (!response.ok) {
      const error = await response.text();
      return {
        ok: false,
        output: `CLAW search failed: ${response.status} - ${error}`,
      };
    }

    return await response.json();
  } catch (error) {
    clearTimeout(timeoutId);
    if (error instanceof Error && error.name === "AbortError") {
      return {
        ok: false,
        output: `CLAW search timeout after ${config.timeout}s`,
      };
    }
    return {
      ok: false,
      output: `CLAW search error: ${error instanceof Error ? error.message : String(error)}`,
    };
  }
}

/**
 * Call CLAW Python's rag_documents tool to list ingested documents
 */
export async function clawRagDocuments(
  config: ClawRestConfig,
  request: RagDocumentsRequest
): Promise<RagDocumentsResult> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), config.timeout * 1000);

  try {
    const response = await fetch(`${config.baseUrl}/api/tools/rag_documents`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-stockroom-key": config.internalKey,
        "x-stockroom-company": request.companyId,
        "x-stockroom-user": request.userId,
      },
      body: JSON.stringify({}),
      signal: controller.signal,
    });

    clearTimeout(timeoutId);

    if (!response.ok) {
      const error = await response.text();
      return {
        ok: false,
        output: `CLAW documents failed: ${response.status} - ${error}`,
      };
    }

    return await response.json();
  } catch (error) {
    clearTimeout(timeoutId);
    if (error instanceof Error && error.name === "AbortError") {
      return {
        ok: false,
        output: `CLAW documents timeout after ${config.timeout}s`,
      };
    }
    return {
      ok: false,
      output: `CLAW documents error: ${error instanceof Error ? error.message : String(error)}`,
    };
  }
}

/**
 * Format search results for MCP tool output
 */
export function formatSearchResults(result: RagSearchResult): {
  text: string;
  structured: Record<string, unknown>;
} {
  if (!result.ok || !result.data) {
    return {
      text: result.output,
      structured: { ok: false, error: result.output },
    };
  }

  const { passages, abstained, best_score, min_score } = result.data;

  if (abstained || passages.length === 0) {
    return {
      text: `No relevant documents found. Best similarity score ${best_score.toFixed(3)} is below the threshold ${min_score}.`,
      structured: {
        ok: true,
        abstained: true,
        best_score,
        min_score,
        passages: [],
      },
    };
  }

  const citations = passages
    .map((p, idx) => {
      const score = (p.score * 100).toFixed(1);
      return `[${idx + 1}] ${p.path} (chunk ${p.chunk_index}, relevance: ${score}%)\n${p.content}`;
    })
    .join("\n\n");

  const summary = `Found ${passages.length} relevant passage${passages.length === 1 ? "" : "s"} (best score: ${(best_score * 100).toFixed(1)}%):\n\n${citations}`;

  return {
    text: summary,
    structured: {
      ok: true,
      abstained: false,
      best_score,
      passages: passages.map((p) => ({
        path: p.path,
        chunk_index: p.chunk_index,
        content: p.content,
        score: p.score,
        metadata: p.metadata,
      })),
    },
  };
}

/**
 * Check if CLAW REST API is available
 */
export async function checkClawHealth(config: ClawRestConfig): Promise<boolean> {
  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 5000);

    const response = await fetch(`${config.baseUrl}/api/health`, {
      method: "GET",
      headers: {
        "x-stockroom-key": config.internalKey,
      },
      signal: controller.signal,
    });

    clearTimeout(timeoutId);
    return response.ok;
  } catch {
    return false;
  }
}
