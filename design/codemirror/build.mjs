// Make the bundle and its licences again: npm ci --ignore-scripts && node build.mjs [folder]
// The hub never runs this: what it makes is in the repository.
import { build } from "esbuild";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url)), out = process.argv[2] ?? `${here}../../agent_room/static/vendor`;
const made = await build({ absWorkingDir: here, entryPoints: ["entry.js"], bundle: true, minify: true, format: "esm", target: "es2022",
  legalComments: "none", metafile: true, write: false,
  banner: { js: "/* CodeMirror 6, by Marijn Haverbeke and others, MIT: see codemirror.LICENSE. Made by build.mjs, not by hand. */" } });

const [{ inputs }] = Object.values(made.metafile.outputs);
const used = [...new Set(Object.keys(inputs).map((file) => /^node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(file)?.[1]).filter(Boolean))].sort();
const licences = used.map((name) => {
  const folder = `${here}node_modules/${name}`, { version, license } = JSON.parse(readFileSync(`${folder}/package.json`, "utf8"));
  if (license !== "MIT") throw new Error(`${name} is ${license}`);
  return [`${name} ${version}`, readFileSync(`${folder}/${readdirSync(folder).find((file) => /^licen[cs]e/i.test(file))}`, "utf8").trim()];
});
const texts = new Map();  // most of them share one text
for (const [name, text] of licences) texts.set(text, [...texts.get(text) ?? [], name]);
mkdirSync(out, { recursive: true });
writeFileSync(`${out}/codemirror.js`, made.outputFiles[0].contents);
writeFileSync(`${out}/codemirror.LICENSE`, [...texts].map(([text, names]) => `${names.join("\n")}\n\n${text}\n`).join(`\n${"-".repeat(80)}\n\n`));
