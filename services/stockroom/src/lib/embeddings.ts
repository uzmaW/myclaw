/**
 * Embedding generation service for semantic search
 * Uses OpenAI API (or Workers AI) to generate text embeddings
 */

export interface EmbeddingOptions {
  model?: string;
  dimensions?: number;
}

export interface EmbeddingResult {
  embedding: number[];
  tokens: number;
}

export interface BatchEmbeddingResult {
  embeddings: number[][];
  totalTokens: number;
}

const DEFAULT_MODEL = "text-embedding-3-small";
const DEFAULT_DIMENSIONS = 1536;
const MAX_BATCH_SIZE = 100;
const MAX_TOKENS_PER_REQUEST = 8191;

/**
 * Generate embedding for a single text
 */
export async function generateEmbedding(
  text: string,
  apiKey: string,
  options: EmbeddingOptions = {}
): Promise<EmbeddingResult> {
  const model = options.model || DEFAULT_MODEL;
  const dimensions = options.dimensions || DEFAULT_DIMENSIONS;

  const response = await fetch("https://api.openai.com/v1/embeddings", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey}`,
    },
    body: JSON.stringify({
      input: text,
      model,
      dimensions,
    }),
  });

  if (!response.ok) {
    const error = await response.text();
    throw new Error(`OpenAI API error: ${response.status} - ${error}`);
  }

  const data = await response.json() as {
    data: Array<{ embedding: number[] }>;
    usage: { total_tokens: number };
  };

  return {
    embedding: data.data[0].embedding,
    tokens: data.usage.total_tokens,
  };
}

/**
 * Generate embeddings for multiple texts in batches
 */
export async function generateBatchEmbeddings(
  texts: string[],
  apiKey: string,
  options: EmbeddingOptions = {}
): Promise<BatchEmbeddingResult> {
  if (texts.length === 0) {
    return { embeddings: [], totalTokens: 0 };
  }

  const model = options.model || DEFAULT_MODEL;
  const dimensions = options.dimensions || DEFAULT_DIMENSIONS;

  // Split into batches if needed
  const batches: string[][] = [];
  for (let i = 0; i < texts.length; i += MAX_BATCH_SIZE) {
    batches.push(texts.slice(i, i + MAX_BATCH_SIZE));
  }

  const allEmbeddings: number[][] = [];
  let totalTokens = 0;

  for (const batch of batches) {
    const response = await fetch("https://api.openai.com/v1/embeddings", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${apiKey}`,
      },
      body: JSON.stringify({
        input: batch,
        model,
        dimensions,
      }),
    });

    if (!response.ok) {
      const error = await response.text();
      throw new Error(`OpenAI API error: ${response.status} - ${error}`);
    }

    const data = await response.json() as {
      data: Array<{ embedding: number[] }>;
      usage: { total_tokens: number };
    };

    allEmbeddings.push(...data.data.map((d) => d.embedding));
    totalTokens += data.usage.total_tokens;
  }

  return {
    embeddings: allEmbeddings,
    totalTokens,
  };
}

/**
 * Chunk text into smaller pieces for embedding
 * Uses sentence boundaries when possible
 */
export function chunkText(
  text: string,
  maxTokens: number = 512,
  overlap: number = 50
): string[] {
  // Simple token estimation: ~4 characters per token
  const maxChars = maxTokens * 4;
  const overlapChars = overlap * 4;

  const chunks: string[] = [];
  
  // Split by paragraphs first
  const paragraphs = text.split(/\n\n+/);
  let currentChunk = "";

  for (const para of paragraphs) {
    // If paragraph alone is too long, split by sentences
    if (para.length > maxChars) {
      if (currentChunk) {
        chunks.push(currentChunk.trim());
        currentChunk = "";
      }

      const sentences = para.match(/[^.!?]+[.!?]+/g) || [para];
      for (const sentence of sentences) {
        if (currentChunk.length + sentence.length > maxChars) {
          if (currentChunk) {
            chunks.push(currentChunk.trim());
            // Keep overlap from previous chunk
            currentChunk = currentChunk.slice(-overlapChars) + sentence;
          } else {
            // Single sentence is too long, split by words
            const words = sentence.split(/\s+/);
            let wordChunk = "";
            for (const word of words) {
              if (wordChunk.length + word.length + 1 > maxChars) {
                if (wordChunk) {
                  chunks.push(wordChunk.trim());
                  wordChunk = wordChunk.slice(-overlapChars) + " " + word;
                } else {
                  chunks.push(word);
                }
              } else {
                wordChunk += (wordChunk ? " " : "") + word;
              }
            }
            if (wordChunk) {
              currentChunk = wordChunk;
            }
          }
        } else {
          currentChunk += (currentChunk ? " " : "") + sentence;
        }
      }
    } else if (currentChunk.length + para.length > maxChars) {
      chunks.push(currentChunk.trim());
      currentChunk = para;
    } else {
      currentChunk += (currentChunk ? "\n\n" : "") + para;
    }
  }

  if (currentChunk) {
    chunks.push(currentChunk.trim());
  }

  return chunks.filter((chunk) => chunk.length > 0);
}

/**
 * Calculate cosine similarity between two vectors
 */
export function cosineSimilarity(a: number[], b: number[]): number {
  if (a.length !== b.length) {
    throw new Error("Vectors must have the same length");
  }

  let dotProduct = 0;
  let normA = 0;
  let normB = 0;

  for (let i = 0; i < a.length; i++) {
    dotProduct += a[i] * b[i];
    normA += a[i] * a[i];
    normB += b[i] * b[i];
  }

  if (normA === 0 || normB === 0) {
    return 0;
  }

  return dotProduct / (Math.sqrt(normA) * Math.sqrt(normB));
}

/**
 * Estimate token count for text (rough approximation)
 */
export function estimateTokens(text: string): number {
  // OpenAI's rule of thumb: 1 token ≈ 4 characters for English
  return Math.ceil(text.length / 4);
}
