// Regenerates backend/assistant_kb.json, the policy text behind the Ask HR assistant, from the real
// policy pages and Help guide. Run after editing PolicyDocument.jsx / CompOffPolicy.jsx / Help.jsx:
//   cd frontend && node scripts/build-policy-kb.mjs
import { build } from "esbuild";
import { writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createRequire } from "node:module";

const here = resolve(new URL(".", import.meta.url).pathname);
const out = join(mkdtempSync(join(tmpdir(), "kb-")), "kb.cjs");
await build({
  entryPoints: [join(here, "policy-kb-entry.jsx")], bundle: true, platform: "node", format: "cjs", outfile: out, logLevel: "error",
  jsx: "automatic", loader: { ".svg": "dataurl", ".png": "dataurl", ".css": "empty" },
  define: { "import.meta.env": '{"VITE_API_URL":""}' },
  alias: Object.fromEntries(["react", "react-dom", "react-router-dom"].map((m) => [m, resolve(here, "../node_modules", m)])),
});
const origErr = console.error; console.error = () => {}; // React's SSR layout-effect warning
const { docs, help } = createRequire(import.meta.url)(out).render();
console.error = origErr;

const ent = (s) => s.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#x27;|&#39;/g, "'").replace(/&nbsp;/g, " ");
function toText(html) {
  return ent(html
    .replace(/<\/(tr)>/g, "\n").replace(/<\/(td|th)>/g, " | ")
    .replace(/<li[^>]*>/g, "\n- ").replace(/<\/(p|div|ul|ol|h\d|table)>/g, "\n").replace(/<br\s*\/?>/g, "\n")
    .replace(/<[^>]+>/g, "")).replace(/[ \t]+\n/g, "\n").replace(/ *\| *\n/g, "\n").replace(/\n{3,}/g, "\n\n").replace(/[ \t]{2,}/g, " ").trim();
}
const chunks = [];
for (const { doc, html } of docs) {
  const parts = html.split(/<h2[^>]*>/);
  parts.slice(1).forEach((p, i) => {
    const [title, ...rest] = p.split("</h2>");
    const text = toText(rest.join("</h2>"));
    if (text.length > 30 && !/^Public holidays/.test(toText(title))) chunks.push({ id: `${doc.toLowerCase().replace(/\W+/g, "-")}-${i}`, doc, title: toText(title), text });
  });
  const pre = toText(parts[0]);
  if (pre.length > 30) chunks.unshift({ id: `${doc.toLowerCase().replace(/\W+/g, "-")}-intro`, doc, title: `${doc} (overview)`, text: pre });
}
help.forEach((h, i) => { const text = toText(h.html); if (text.length > 30) chunks.push({ id: `help-${i}`, doc: h.doc, title: h.title, text }); });
writeFileSync(resolve(here, "../../backend/assistant_kb.json"), JSON.stringify({ generated: new Date().toISOString().slice(0, 10), chunks }, null, 1));
console.log(`${chunks.length} chunks, ${chunks.reduce((n, c) => n + c.text.length, 0)} chars`);
chunks.forEach((c) => console.log(`${c.doc.padEnd(16)} ${String(c.text.length).padStart(6)}  ${c.title}`));
