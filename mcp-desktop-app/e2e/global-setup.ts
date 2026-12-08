import fs from "node:fs/promises";
import path from "node:path";

export default async function globalSetup(): Promise<void> {
  const videosDir = path.resolve(process.cwd(), "videos");
  await fs.rm(videosDir, { recursive: true, force: true });
  await fs.mkdir(videosDir, { recursive: true });
}
