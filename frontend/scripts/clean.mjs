// Removes the previous build before esbuild writes a new one, so chunks
// with an old hash in their name do not pile up next to the panel.
//
import { readdirSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";

const out = fileURLToPath(new URL("../../custom_components/storage_manager/frontend/", import.meta.url));
for (const name of readdirSync(out)) {
  if (name.endsWith(".js")) rmSync(out + name);
}
