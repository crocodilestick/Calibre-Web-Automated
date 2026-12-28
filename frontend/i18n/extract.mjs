/** Prints every text of the app as JSON: [{id, many, refs}]. scripts/update_webapp_translations.py
 * turns it into webapp.pot. */
import { readFileSync, readdirSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { SKIP_FILES, transformScript, transformSvelte } from './transform.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const messages = new Map();
for (const e of readdirSync(join(root, 'src'), { recursive: true, withFileTypes: true }).sort((a, b) => (join(a.parentPath, a.name) < join(b.parentPath, b.name) ? -1 : 1))) {
	const file = join(e.parentPath, e.name);
	if (!e.isFile() || !/\.(svelte|ts)$/.test(file) || SKIP_FILES.test(file)) continue;
	const { found } = (file.endsWith('.svelte') ? transformSvelte : transformScript)(readFileSync(file, 'utf8'), file);
	for (const f of found) {
		const m = messages.get(f.id) ?? { id: f.id, many: null, refs: [] };
		m.many ??= f.many;
		const ref = `frontend/${relative(root, f.file)}`;
		if (!m.refs.includes(ref)) m.refs.push(ref);
		if (process.env.LINES) (m.at ??= []).push(`${f.file.split("/src/")[1]}:${f.line}`);
		messages.set(f.id, m);
	}
}
console.log(JSON.stringify([...messages.values()]));
