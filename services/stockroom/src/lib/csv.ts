import type { ImportRow } from "../types";

const HEADERS = ["customer", "total_cents", "currency", "note", "created_at"];

function splitRecords(text: string): string[][] {
  const records: string[][] = [];
  let record: string[] = [];
  let field = "";
  let quoted = false;
  const source = text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");

  for (let index = 0; index < source.length; index += 1) {
    const character = source[index];
    if (quoted) {
      if (character === '"') {
        if (source[index + 1] === '"') {
          field += '"';
          index += 1;
        } else {
          quoted = false;
        }
      } else {
        field += character;
      }
      continue;
    }
    if (character === '"') {
      quoted = true;
    } else if (character === ",") {
      record.push(field);
      field = "";
    } else if (character === "\n") {
      record.push(field);
      records.push(record);
      record = [];
      field = "";
    } else {
      field += character;
    }
  }
  if (field.length > 0 || record.length > 0) {
    record.push(field);
    records.push(record);
  }
  return records.filter((item) => item.some((value) => value.trim() !== ""));
}

function normalizeHeader(value: string): string {
  return value.trim().toLowerCase().replace(/[\s-]+/g, "_");
}

export function parseCsvOrders(text: string): ImportRow[] {
  const records = splitRecords(text);
  if (records.length === 0) return [];
  const header = records[0].map(normalizeHeader);
  const missing = HEADERS.filter((name) => !header.includes(name));
  if (missing.length > 0) {
    throw new Error(`CSV is missing required column(s): ${missing.join(", ")}`);
  }

  const rows: ImportRow[] = [];
  for (let index = 1; index < records.length; index += 1) {
    const values = records[index];
    const row: Record<string, string> = {};
    header.forEach((name, column) => {
      row[name] = values[column]?.trim() ?? "";
    });
    const rowNumber = index;
    const totalCents = Number(row.total_cents);
    const createdAt = row.created_at || new Date().toISOString();
    const problems: string[] = [];
    if (!row.customer) problems.push("customer is required");
    if (!Number.isFinite(totalCents) || totalCents < 0) {
      problems.push("total_cents must be a non-negative number");
    }
    if (row.currency && !/^[A-Za-z]{3}$/.test(row.currency)) {
      problems.push("currency must be a three-letter code");
    }
    const parsedDate = Date.parse(createdAt);
    if (Number.isNaN(parsedDate)) {
      problems.push("created_at must be an ISO date");
    }
    rows.push({
      rowNumber,
      customer: row.customer,
      totalCents: Number.isFinite(totalCents) ? totalCents : 0,
      currency: (row.currency || "USD").toUpperCase(),
      note: row.note ?? "",
      createdAt: Number.isNaN(parsedDate) ? "" : new Date(parsedDate).toISOString(),
      ...(problems.length > 0 ? { error: problems.join("; ") } : {}),
    });
  }
  return rows;
}
