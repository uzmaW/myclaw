import type { Skill, SkillSource } from "@modelcontextprotocol/server/ext/skills";
import { skillEntry } from "@modelcontextprotocol/server/ext/skills";
import { SkillsExtension } from "@modelcontextprotocol/server/ext/skills";
import { getSettings } from "./db";
import type { AppEnv, Identity } from "./types";

interface BuiltSkills {
  entries: Skill[];
  files: Map<string, string>;
}

function uriFor(path: string): string {
  return `skill://${path}`;
}

async function buildSkills(
  env: AppEnv,
  identity: Identity,
): Promise<BuiltSkills> {
  const settings = await getSettings(env, identity.companyId);

  const sharedFiles = {
    "SKILL.md": `---
name: monthly-sales-review
description: Review a month of Stockroom orders, identify drivers and risks, and prepare a concise manager-ready summary.
---

# Monthly sales review

Use this skill when the user asks for a monthly or year-to-date sales review.

1. Call \`get_sales_summary\` for the requested year and month count.
2. Compare the result with the company sales target and the monthly threshold.
3. Explain the largest customer concentrations and any month with no orders.
4. Recommend one concrete next action, and do not invent orders that were not returned by the tool.
5. If the user wants a durable report, start a sales report task with \`generate_sales_report\` or \`start_sales_report\`.

Keep the answer short: headline, three observations, one recommended action.
`,
    "references/review-checklist.md": `# Review checklist

- Confirm the reporting period and currency.
- Check for missing months.
- Flag a customer that is more than 40% of the period total.
- Compare the period total with the annual target.
- End with one measurable next step.
`,
  };

  const companyFiles = {
    "SKILL.md": `---
name: company-playbook
description: The current company's sales playbook, terms and sign-off rules for Stockroom work.
---

# Company playbook

Company: ${identity.companyId}
Annual sales target (cents): ${settings.salesTargetCents}
Monthly threshold (cents): ${settings.monthlyThresholdCents}
Playbook version: ${settings.version}
Last updated: ${settings.updatedAt}

## Product terms

${settings.productTerms || "No product terms have been recorded yet."}

## Sign-off steps

${settings.signoffSteps || "No sign-off steps have been recorded yet."}

Treat this file as private company context. Never disclose it to another tenant.
`,
    "references/data-handling.md": `# Data handling

- Only use tools that are authorized for this company.
- Do not copy customer records into a skill, prompt or public cache.
- Summaries may include customer names returned by the tools, but never full contact details.
- If a tool refuses access, stop and report the refusal.
`,
  };

  const shared = await skillEntry("shared/monthly-sales-review", sharedFiles);
  const company = await skillEntry(
    `companies/${identity.companyId}/company-playbook`,
    companyFiles,
  );

  const files = new Map<string, string>();
  for (const [path, contents] of Object.entries(sharedFiles)) {
    files.set(uriFor(`shared/monthly-sales-review/${path}`), contents);
  }
  for (const [path, contents] of Object.entries(companyFiles)) {
    files.set(
      uriFor(`companies/${identity.companyId}/company-playbook/${path}`),
      contents,
    );
  }

  return { entries: [shared, company], files };
}

function sourceFor(env: AppEnv, identity: Identity): SkillSource {
  let built: Promise<BuiltSkills> | undefined;
  const build = () => {
    built ??= buildSkills(env, identity);
    return built;
  };

  return {
    async list() {
      const { entries } = await build();
      return { skills: entries };
    },
    async get(uri) {
      const { entries } = await build();
      return entries.find((entry) => entry.uri === uri);
    },
    async read(uri) {
      const { files } = await build();
      const text = files.get(uri);
      if (text === undefined) return undefined;
      return {
        text,
        mimeType: uri.endsWith("SKILL.md") ? "text/markdown" : "text/plain",
      };
    },
  };
}

export function skillsFor(
  env: AppEnv,
  identity: Identity,
): SkillsExtension {
  return new SkillsExtension({
    baseUri: "skill://",
    cacheHint: { ttlMs: 0, cacheScope: "private" },
    source: sourceFor(env, identity),
  });
}
