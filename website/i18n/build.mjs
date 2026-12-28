// Writes the translated docs before Astro builds the site: every page in every language that has a
// <language>.po here and an entry in src/locales.mjs, plus the sidebar's labels. The results are
// not committed.
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import GithubSlugger from 'github-slugger';
import { ALL } from '../src/locales.mjs';
import { sidebarLabels } from '../src/sidebar.mjs';
import { mapTexts, readPo } from './pages.mjs';

const WEBLATE = 'https://hosted.weblate.org/projects/calibre-web-automated/';
const docs = new URL('../src/content/docs/', import.meta.url);
const names = readdirSync(new URL('docs/', docs), { recursive: true, encoding: 'utf8' }).filter((f) => /\.mdx?$/.test(f));

/** pt_BR is pt-br in addresses, zh_Hans_CN is zh-cn. */
const keyOf = (/** @type {string} */ language) => language.toLowerCase().replace(/_han[st]/, '').replaceAll('_', '-');

const plain = (/** @type {string} */ heading) => heading.replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/<[^>]*>|`|\*\*/g, '').trim();

/** @param {string} source @param {Map<string, string>} po @param {string} key */
function translate(source, po, key) {
	const page = mapTexts(source, (t) => po.get(t) ?? t);
	const english = headingLines(source);
	const [before, after] = [new GithubSlugger(), new GithubSlugger()];
	let n = 0;
	let fence = false;
	return page
		.split('\n')
		.map((line) => {
			if (/^\s*(`{3}|~{3})/.test(line)) fence = !fence;
			if (fence) return line;
			const heading = line.match(/^(#{1,6}\s+)(.*)$/);
			if (heading) {
				// Links from anywhere keep working: a heading also answers to its English address.
				const id = before.slug(plain(english[n++]));
				if (id !== after.slug(plain(heading[2]))) line = `${heading[1]}<a id="${id}"></a>${heading[2]}`;
			}
			return line
				.replace(/(\]\(|\bhref=")\/docs(?=[/)"#])/g, `$1/${key}/docs`)
				.replace(/(\]\(|\bfrom ['"]|\bsrc=")(?=\.\.\/)/g, '$1../');
		})
		.join('\n')
		.replace(/^---\n/, `---\neditUrl: ${WEBLATE}\nlastUpdated: false\n`);
}

function headingLines(/** @type {string} */ source) {
	let fence = false;
	return source.split('\n').flatMap((line) => {
		if (/^\s*(`{3}|~{3})/.test(line)) fence = !fence;
		const m = fence ? null : line.match(/^#{1,6}\s+(.*)$/);
		return m ? [m[1]] : [];
	});
}

/** @type {Record<string, Record<string, string>>} */
const sidebar = {};
for (const key of Object.keys(ALL)) if (key !== 'root') rmSync(new URL(`${key}/`, docs), { recursive: true, force: true });
for (const file of readdirSync(new URL('./', import.meta.url)).filter((f) => f.endsWith('.po')).sort()) {
	const key = keyOf(file.slice(0, -3));
	if (!(key in ALL)) {
		console.log(`${file}: add '${key}' to src/locales.mjs to show this language`);
		continue;
	}
	const po = readPo(readFileSync(new URL(file, import.meta.url), 'utf8'));
	if (!po.size) continue;
	for (const name of names) {
		const to = new URL(`${key}/docs/${name.replaceAll('\\', '/')}`, docs);
		mkdirSync(dirname(fileURLToPath(to)), { recursive: true });
		writeFileSync(to, translate(readFileSync(new URL(`docs/${name}`, docs), 'utf8'), po, key));
	}
	sidebar[key] = Object.fromEntries(sidebarLabels().flatMap((l) => (po.has(l) ? [[l, po.get(l)]] : [])));
	console.log(`${key}: ${names.length} pages`);
}
mkdirSync(new URL('../src/i18n/', import.meta.url), { recursive: true });
writeFileSync(new URL('../src/i18n/sidebar.json', import.meta.url), JSON.stringify(sidebar, null, '\t'));
