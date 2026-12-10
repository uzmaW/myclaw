/**
 * pgvector database operations for semantic search
 * Requires Neon PostgreSQL with pgvector extension
 */

// Hyperdrive type is auto-generated in worker-configuration.d.ts
// import type { Hyperdrive } from "@cloudflare/workers-types";

export interface Document {
  id: string;
  companyId: string;
  title: string;
  sourceType: "upload" | "skill" | "order" | "report" | "manual";
  sourceUrl?: string;
  content: string;
  metadata: Record<string, unknown>;
  createdAt: string;
  createdBy: string;
  updatedAt: string;
}

export interface DocumentChunk {
  id: string;
  documentId: string;
  companyId: string;
  chunkIndex: number;
  content: string;
  embedding: number[];
  tokenCount: number;
  metadata: Record<string, unknown>;
  createdAt: string;
}

export interface SearchResult {
  chunk: DocumentChunk;
  document: Document;
  similarity: number;
}

export interface SearchQuery {
  id: string;
  companyId: string;
  userId: string;
  query: string;
  queryEmbedding: number[];
  resultsCount: number;
  minSimilarity?: number;
  maxSimilarity?: number;
  searchType: "semantic" | "hybrid" | "keyword";
  metadata: Record<string, unknown>;
  createdAt: string;
}

/**
 * Create a new document
 */
export async function createDocument(
  db: Hyperdrive,
  document: Omit<Document, "createdAt" | "updatedAt">
): Promise<Document> {
  const sql = `
    INSERT INTO documents (id, company_id, title, source_type, source_url, content, metadata, created_by)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
    RETURNING id, company_id as "companyId", title, source_type as "sourceType", 
              source_url as "sourceUrl", content, metadata, created_by as "createdBy",
              created_at as "createdAt", updated_at as "updatedAt"
  `;

  const result = await db.prepare(sql).bind(
    document.id,
    document.companyId,
    document.title,
    document.sourceType,
    document.sourceUrl || null,
    document.content,
    JSON.stringify(document.metadata),
    document.createdBy
  ).first<Document>();

  if (!result) {
    throw new Error("Failed to create document");
  }

  return result;
}

/**
 * Get document by ID
 */
export async function getDocument(
  db: Hyperdrive,
  companyId: string,
  documentId: string
): Promise<Document | null> {
  const sql = `
    SELECT id, company_id as "companyId", title, source_type as "sourceType",
           source_url as "sourceUrl", content, metadata, created_by as "createdBy",
           created_at as "createdAt", updated_at as "updatedAt"
    FROM documents
    WHERE id = $1 AND company_id = $2
  `;

  return await db.prepare(sql).bind(documentId, companyId).first<Document>();
}

/**
 * List documents for a company
 */
export async function listDocuments(
  db: Hyperdrive,
  companyId: string,
  options: {
    sourceType?: string;
    limit?: number;
    offset?: number;
  } = {}
): Promise<{ documents: Document[]; total: number }> {
  const { sourceType, limit = 50, offset = 0 } = options;

  let sql = `
    SELECT id, company_id as "companyId", title, source_type as "sourceType",
           source_url as "sourceUrl", content, metadata, created_by as "createdBy",
           created_at as "createdAt", updated_at as "updatedAt"
    FROM documents
    WHERE company_id = $1
  `;

  const params: unknown[] = [companyId];
  
  if (sourceType) {
    sql += ` AND source_type = $${params.length + 1}`;
    params.push(sourceType);
  }

  sql += ` ORDER BY created_at DESC LIMIT $${params.length + 1} OFFSET $${params.length + 2}`;
  params.push(limit, offset);

  const { results } = await db.prepare(sql).bind(...params).all<Document>();

  // Get total count
  let countSql = `SELECT COUNT(*) as count FROM documents WHERE company_id = $1`;
  const countParams: unknown[] = [companyId];
  
  if (sourceType) {
    countSql += ` AND source_type = $2`;
    countParams.push(sourceType);
  }

  const countResult = await db.prepare(countSql).bind(...countParams).first<{ count: number }>();
  const total = countResult?.count || 0;

  return { documents: results, total };
}

/**
 * Delete document and its chunks
 */
export async function deleteDocument(
  db: Hyperdrive,
  companyId: string,
  documentId: string
): Promise<boolean> {
  const sql = `DELETE FROM documents WHERE id = $1 AND company_id = $2`;
  const result = await db.prepare(sql).bind(documentId, companyId).run();
  return result.meta.changes > 0;
}

/**
 * Create document chunks with embeddings
 */
export async function createDocumentChunks(
  db: Hyperdrive,
  chunks: Array<Omit<DocumentChunk, "createdAt">>
): Promise<void> {
  if (chunks.length === 0) return;

  // Insert in batches of 100
  const batchSize = 100;
  for (let i = 0; i < chunks.length; i += batchSize) {
    const batch = chunks.slice(i, i + batchSize);
    
    const values = batch.map((_, idx) => {
      const baseIdx = idx * 7;
      return `($${baseIdx + 1}, $${baseIdx + 2}, $${baseIdx + 3}, $${baseIdx + 4}, $${baseIdx + 5}, $${baseIdx + 6}, $${baseIdx + 7})`;
    }).join(", ");

    const sql = `
      INSERT INTO document_chunks (id, document_id, company_id, chunk_index, content, embedding, token_count)
      VALUES ${values}
    `;

    const params: unknown[] = [];
    for (const chunk of batch) {
      params.push(
        chunk.id,
        chunk.documentId,
        chunk.companyId,
        chunk.chunkIndex,
        chunk.content,
        JSON.stringify(chunk.embedding), // pgvector accepts JSON array
        chunk.tokenCount
      );
    }

    await db.prepare(sql).bind(...params).run();
  }
}

/**
 * Semantic search using cosine similarity
 */
export async function semanticSearch(
  db: Hyperdrive,
  companyId: string,
  queryEmbedding: number[],
  options: {
    limit?: number;
    minSimilarity?: number;
    sourceTypes?: string[];
  } = {}
): Promise<SearchResult[]> {
  const { limit = 10, minSimilarity = 0.7, sourceTypes } = options;

  let sql = `
    SELECT 
      dc.id, dc.document_id as "documentId", dc.company_id as "companyId",
      dc.chunk_index as "chunkIndex", dc.content, dc.embedding,
      dc.token_count as "tokenCount", dc.metadata, dc.created_at as "createdAt",
      d.id as "doc_id", d.title as "doc_title", d.source_type as "doc_sourceType",
      d.source_url as "doc_sourceUrl", d.content as "doc_content",
      d.metadata as "doc_metadata", d.created_by as "doc_createdBy",
      d.created_at as "doc_createdAt", d.updated_at as "doc_updatedAt",
      1 - (dc.embedding <=> $1::vector) as similarity
    FROM document_chunks dc
    JOIN documents d ON dc.document_id = d.id
    WHERE dc.company_id = $2
  `;

  const params: unknown[] = [JSON.stringify(queryEmbedding), companyId];
  let paramIdx = 2;

  if (sourceTypes && sourceTypes.length > 0) {
    sql += ` AND d.source_type = ANY($${++paramIdx})`;
    params.push(sourceTypes);
  }

  sql += ` AND (1 - (dc.embedding <=> $1::vector)) >= $${++paramIdx}`;
  params.push(minSimilarity);

  sql += ` ORDER BY similarity DESC LIMIT $${++paramIdx}`;
  params.push(limit);

  const { results } = await db.prepare(sql).bind(...params).all<any>();

  return results.map((row: any) => ({
    chunk: {
      id: row.id,
      documentId: row.documentId,
      companyId: row.companyId,
      chunkIndex: row.chunkIndex,
      content: row.content,
      embedding: JSON.parse(row.embedding),
      tokenCount: row.tokenCount,
      metadata: row.metadata,
      createdAt: row.createdAt,
    },
    document: {
      id: row.doc_id,
      companyId: row.companyId,
      title: row.doc_title,
      sourceType: row.doc_sourceType,
      sourceUrl: row.doc_sourceUrl,
      content: row.doc_content,
      metadata: row.doc_metadata,
      createdBy: row.doc_createdBy,
      createdAt: row.doc_createdAt,
      updatedAt: row.doc_updatedAt,
    },
    similarity: row.similarity,
  }));
}

/**
 * Log search query for analytics
 */
export async function logSearchQuery(
  db: Hyperdrive,
  query: Omit<SearchQuery, "createdAt">
): Promise<void> {
  const sql = `
    INSERT INTO search_queries (id, company_id, user_id, query, query_embedding, 
                                results_count, min_similarity, max_similarity, 
                                search_type, metadata)
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
  `;

  await db.prepare(sql).bind(
    query.id,
    query.companyId,
    query.userId,
    query.query,
    JSON.stringify(query.queryEmbedding),
    query.resultsCount,
    query.minSimilarity || null,
    query.maxSimilarity || null,
    query.searchType,
    JSON.stringify(query.metadata)
  ).run();
}

/**
 * Get document statistics for a company
 */
export async function getDocumentStats(
  db: Hyperdrive,
  companyId: string
): Promise<Record<string, { documentCount: number; chunkCount: number; totalTokens: number }>> {
  const sql = `
    SELECT source_type as "sourceType", 
           document_count as "documentCount",
           chunk_count as "chunkCount",
           total_tokens as "totalTokens"
    FROM document_stats
    WHERE company_id = $1
  `;

  const { results } = await db.prepare(sql).bind(companyId).all<{
    sourceType: string;
    documentCount: number;
    chunkCount: number;
    totalTokens: number;
  }>();

  const stats: Record<string, any> = {};
  for (const row of results) {
    stats[row.sourceType] = {
      documentCount: row.documentCount,
      chunkCount: row.chunkCount,
      totalTokens: row.totalTokens,
    };
  }

  return stats;
}
