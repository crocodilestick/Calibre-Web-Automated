// Prints every text of the wiki as JSON, for scripts/update_wiki_translations.py:
// [{ "id": text, "refs": [file] }]
import { readFileSync, readdirSync } from 'node:fs';
import { sidebarLabels } from '../src/sidebar.mjs';
import { texts, WORDS } from './pages.mjs';

const docs = new URL('../src/content/docs/docs/', import.meta.url);
const found = new Map();
const add = (/** @type {string} */ id, /** @type {string} */ ref) => {
	if (!found.has(id)) found.set(id, new Set());
	found.get(id).add(ref);
};
for (const label of sidebarLabels()) add(label, 'website/src/sidebar.mjs');
for (const word of WORDS) add(word, 'website/i18n/pages.mjs');
for (const name of readdirSync(docs, { recursive: true, encoding: 'utf8' }).filter((f) => /\.mdx?$/.test(f)).sort()) {
	const path = name.replaceAll('\\', '/');
	for (const id of texts(readFileSync(new URL(path, docs), 'utf8'))) add(id, `website/src/content/docs/docs/${path}`);
}
console.log(JSON.stringify([...found].map(([id, refs]) => ({ id, refs: [...refs] }))));
