// Every field and method the panel uses on itself exists, and every field it sets is read.
//
// The panel is one class made of many files, so a misspelt name is only `undefined` in the
// browser. The type check knows the shared names of panel.d.ts; this looks at all of them.
import { readFileSync, readdirSync } from "node:fs";
import { pathToFileURL } from "node:url";

// from Lit and the browser; `host`: the panel, for its parts
const GIVEN = new Set([
  "addController", "host", "addEventListener", "classList", "clientWidth", "connectedCallback", "contains", "dispatchEvent", "focus",
  "isConnected", "querySelector", "querySelectorAll", "removeEventListener", "renderRoot",
  "requestUpdate", "shadowRoot", "style", "updateComplete",
]);
const add = (map, name, file) => map.has(name) || map.set(name, file);
const code = (text) => text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|\s)\/\/.*$/gm, "");

/** What is wrong in `files` ({ name: text }), one line each. */
export function problems(files) {
  const made = new Map();
  const set = new Map();
  const used = new Map();
  const starts = [];
  for (const [file, text] of Object.entries(files)) {
    const src = code(text);
    for (const [, name] of src.matchAll(/^ {2,6}(?:static |async |get |set |\*)*(\w+)\(.*\) \{$/gm)) add(made, name, file);
    for (const [, block] of src.matchAll(/static properties = \{([\s\S]*?)\};/g))
      for (const [, name] of block.matchAll(/(\w+): \{/g)) add(made, name, file);
    for (const [, name, sets] of src.matchAll(/(?<=\b(?:this|host)\??\.)(\w+)\b(?:\s*(=(?![=>])|\?\?=|\|\|=))?/g)) {
      if (sets) add(set, name, file);
      if (sets !== "=") add(used, name, file); // `this._a ??= x` reads it too
    }
    // a name handed on as text, for this[name]
    for (const [, name] of src.matchAll(/"(_\w+)"/g)) {
      add(set, name, file);
      add(used, name, file);
    }
    // handed on in an object, for Object.assign(this, …)
    for (const [, name] of src.matchAll(/[{,] (_\w+):/g)) add(set, name, file);
    // this[`_archive${what}`]: any name that starts so
    for (const [, start] of src.matchAll(/\b(?:this|host)\[`(\w+)\$\{/g)) starts.push(start);
    // const { a } = this
    for (const [, names] of src.matchAll(/\{([^{}]*)\} = this;/g))
      for (const name of names.split(",")) add(used, name.split(":")[0].trim(), file);
  }
  const found = [];
  const built = (name) => starts.some((start) => name.startsWith(start));
  for (const [name, file] of used)
    if (!made.has(name) && !set.has(name) && !built(name) && !GIVEN.has(name)) found.push(`${file}: ${name} is used, but nobody sets it`);
  for (const [name, file] of new Map([...set, ...made]))
    if (name.startsWith("_") && !used.has(name) && !built(name)) found.push(`${file}: ${name} is there, but nobody uses it`);
  return found.sort();
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const src = new URL("../src/", import.meta.url);
  const names = readdirSync(src, { recursive: true }).filter((n) => n.endsWith(".js") && !n.startsWith("lang"));
  const found = problems(Object.fromEntries(names.map((n) => [n, readFileSync(new URL(n, src), "utf8")])));
  for (const line of found) console.error(`ERROR: ${line}`);
  if (!found.length) console.log("OK: every field and method of the panel exists and is used.");
  process.exitCode = found.length ? 1 : 0;
}
