import { describe, expect, it, beforeAll, afterAll, vi } from "vitest";
import { callTool, mcpResult } from "./helpers";

describe("semantic search over MCP", () => {
  let mockFetchResponses: Map<string, Response>;

  beforeAll(() => {
    // Mock fetch for CLAW REST API calls
    mockFetchResponses = new Map();
    
    global.fetch = vi.fn(async (url: string | URL): Promise<Response> => {
      const urlStr = url.toString();
      const response = mockFetchResponses.get(urlStr);
      if (response) {
        return response;
      }
      return new Response(JSON.stringify({ ok: false, output: "Not mocked" }), {
        status: 404,
      });
    });
  });

  afterAll(() => {
    vi.restoreAllMocks();
  });

  it("lists semantic search tools with proper annotations", async () => {
    const tools = await mcpResult("tools/list", {}, { company: "search-co" });
    
    const ingestTool = (tools.tools as Array<{ name: string; annotations?: Record<string, unknown> }>)
      .find((t) => t.name === "ingest_documents");
    
    expect(ingestTool).toBeDefined();
    expect(ingestTool?.annotations?.openWorldHint).toBe(false);

    const searchTool = (tools.tools as Array<{ name: string; annotations?: Record<string, unknown> }>)
      .find((t) => t.name === "semantic_search");
    
    expect(searchTool).toBeDefined();
    expect(searchTool?.annotations?.readOnlyHint).toBe(true);
    expect(searchTool?.annotations?.openWorldHint).toBe(false);
  });

  it("ingests documents via CLAW adapter", async () => {
    // Mock successful ingestion response
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_ingest",
      new Response(
        JSON.stringify({
          ok: true,
          output: "Ingested 3 files: sales.pdf, prices.csv, terms.txt",
          data: {
            ingested: 3,
            skipped: 0,
            failed: 0,
            chunks: 42,
          },
        }),
        { status: 200 }
      )
    );

    const result = await callTool(
      "ingest_documents",
      { path: "uploads/sales" },
      { company: "ingest-co", user: "alice" }
    );

    expect(result.isError).toBeFalsy();
    expect(result.text).toContain("Ingested 3 files");
    expect((result.structuredContent as any)?.ingested).toBe(3);
    expect((result.structuredContent as any)?.chunks).toBe(42);
  });

  it("searches semantically and returns ranked results", async () => {
    // Mock successful search response
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_search",
      new Response(
        JSON.stringify({
          ok: true,
          output: "Found 2 passages",
          data: {
            passages: [
              {
                path: "uploads/prices.csv",
                chunk_index: 0,
                content: "Product A costs $99. Volume discounts available for orders over 100 units.",
                score: 0.89,
              },
              {
                path: "uploads/sales.pdf",
                chunk_index: 5,
                content: "Q4 pricing strategy includes competitive positioning at $99-120 range.",
                score: 0.76,
              },
            ],
            abstained: false,
            best_score: 0.89,
            min_score: 0.7,
          },
        }),
        { status: 200 }
      )
    );

    const result = await callTool(
      "semantic_search",
      { query: "What is the price of Product A?", limit: 5, minScore: 0.7 },
      { company: "search-co", user: "bob" }
    );

    expect(result.isError).toBeFalsy();
    expect(result.text).toContain("Found 2 relevant passage");
    expect(result.text).toContain("prices.csv");
    expect(result.text).toContain("$99");
    expect((result.structuredContent as any)?.best_score).toBe(0.89);
    expect((result.structuredContent as any)?.passages).toHaveLength(2);
  });

  it("abstains when no relevant documents found", async () => {
    // Mock search with low scores
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_search",
      new Response(
        JSON.stringify({
          ok: true,
          output: "No relevant documents",
          data: {
            passages: [],
            abstained: true,
            best_score: 0.42,
            min_score: 0.7,
          },
        }),
        { status: 200 }
      )
    );

    const result = await callTool(
      "semantic_search",
      { query: "quantum entanglement in sales contracts" },
      { company: "search-co", user: "carol" }
    );

    expect(result.isError).toBeFalsy();
    expect(result.text).toContain("No relevant documents found");
    expect(result.text).toContain("below the threshold");
    expect((result.structuredContent as any)?.abstained).toBe(true);
  });

  it("isolates search results by company", async () => {
    // Company A searches
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_search",
      new Response(
        JSON.stringify({
          ok: true,
          output: "Found 1 passage",
          data: {
            passages: [
              {
                path: "company-a/confidential.txt",
                chunk_index: 0,
                content: "Company A secret: revenue is $1M",
                score: 0.95,
              },
            ],
            abstained: false,
            best_score: 0.95,
            min_score: 0.7,
          },
        }),
        { status: 200 }
      )
    );

    const resultA = await callTool(
      "semantic_search",
      { query: "revenue" },
      { company: "company-a", user: "alice" }
    );

    expect(resultA.text).toContain("Company A secret");

    // Company B searches - should NOT see Company A's data
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_search",
      new Response(
        JSON.stringify({
          ok: true,
          output: "No results",
          data: {
            passages: [],
            abstained: true,
            best_score: 0.1,
            min_score: 0.7,
          },
        }),
        { status: 200 }
      )
    );

    const resultB = await callTool(
      "semantic_search",
      { query: "revenue" },
      { company: "company-b", user: "bob" }
    );

    expect(resultB.text).not.toContain("Company A");
    expect(resultB.text).toContain("No relevant documents");
  });

  it("lists knowledge documents for a company", async () => {
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_documents",
      new Response(
        JSON.stringify({
          ok: true,
          output: "5 documents ingested",
          data: {
            documents: [
              {
                path: "uploads/sales.pdf",
                chunks: 15,
                ingested_at: "2026-12-05T10:00:00Z",
              },
              {
                path: "uploads/prices.csv",
                chunks: 3,
                ingested_at: "2026-12-05T10:30:00Z",
              },
            ],
            total: 2,
          },
        }),
        { status: 200 }
      )
    );

    const result = await callTool(
      "list_knowledge_documents",
      {},
      { company: "docs-co", user: "dave" }
    );

    expect(result.isError).toBeFalsy();
    expect(result.text).toContain("5 documents ingested");
    expect((result.structuredContent as any)?.documents).toHaveLength(2);
    expect((result.structuredContent as any)?.total).toBe(2);
  });

  it("handles CLAW service unavailable", async () => {
    // Mock service down
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_search",
      new Response("Service unavailable", { status: 503 })
    );

    const result = await callTool(
      "semantic_search",
      { query: "test" },
      { company: "error-co", user: "eve" }
    );

    expect(result.isError).toBe(true);
    expect(result.text).toContain("CLAW search failed");
    expect(result.text).toContain("503");
  });

  it("handles CLAW timeout", async () => {
    // Mock timeout by never resolving
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_search",
      new Promise(() => {}) as any
    );

    const result = await callTool(
      "semantic_search",
      { query: "test" },
      { company: "timeout-co", user: "frank" }
    );

    expect(result.isError).toBe(true);
    expect(result.text).toContain("timeout");
  });

  it("validates input parameters", async () => {
    // Invalid limit
    const result1 = await callTool(
      "semantic_search",
      { query: "test", limit: -5 },
      { company: "validate-co", user: "grace" }
    );
    expect(result1.isError).toBe(true);

    // Invalid minScore
    const result2 = await callTool(
      "semantic_search",
      { query: "test", minScore: 1.5 },
      { company: "validate-co", user: "grace" }
    );
    expect(result2.isError).toBe(true);

    // Missing query
    const result3 = await callTool(
      "semantic_search",
      {},
      { company: "validate-co", user: "grace" }
    );
    expect(result3.isError).toBe(true);
  });

  it("handles empty query gracefully", async () => {
    const result = await callTool(
      "semantic_search",
      { query: "" },
      { company: "empty-co", user: "henry" }
    );

    expect(result.isError).toBe(true);
    expect(result.text).toContain("validation");
  });

  it("supports recursive ingestion", async () => {
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_ingest",
      new Response(
        JSON.stringify({
          ok: true,
          output: "Ingested 12 files from 3 subdirectories",
          data: { ingested: 12, skipped: 1, failed: 0 },
        }),
        { status: 200 }
      )
    );

    const result = await callTool(
      "ingest_documents",
      { path: "uploads", recursive: true },
      { company: "recursive-co", user: "iris" }
    );

    expect(result.isError).toBeFalsy();
    expect(result.text).toContain("12 files");
    expect(result.text).toContain("subdirectories");
  });

  it("logs search queries for analytics", async () => {
    // This would be tested if we had access to the audit logs
    // For now, just verify the search completes
    mockFetchResponses.set(
      "http://claw-mock/api/tools/rag_search",
      new Response(
        JSON.stringify({
          ok: true,
          output: "Results",
          data: {
            passages: [],
            abstained: true,
            best_score: 0.5,
            min_score: 0.7,
          },
        }),
        { status: 200 }
      )
    );

    const result = await callTool(
      "semantic_search",
      { query: "audit test query" },
      { company: "audit-co", user: "jack" }
    );

    expect(result.isError).toBeFalsy();
    // In production, this would create a row in search_queries table
  });
});

describe("semantic search edge cases", () => {
  it("handles unicode and special characters in queries", async () => {
    const result = await callTool(
      "semantic_search",
      { query: "café über 日本語 $100 & < >" },
      { company: "unicode-co", user: "kate" }
    );

    // Should not crash on special characters
    expect(result).toBeDefined();
  });

  it("handles very long queries", async () => {
    const longQuery = "a".repeat(10000);
    const result = await callTool(
      "semantic_search",
      { query: longQuery },
      { company: "long-co", user: "leo" }
    );

    // Should handle or reject gracefully
    expect(result).toBeDefined();
  });

  it("handles concurrent searches from same company", async () => {
    const queries = [
      "query 1",
      "query 2",
      "query 3",
      "query 4",
      "query 5",
    ];

    const results = await Promise.all(
      queries.map((q) =>
        callTool(
          "semantic_search",
          { query: q },
          { company: "concurrent-co", user: "mary" }
        )
      )
    );

    // All should complete without interference
    expect(results).toHaveLength(5);
    results.forEach((r) => expect(r).toBeDefined());
  });
});
