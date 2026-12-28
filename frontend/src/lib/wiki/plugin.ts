/**
 * Vite plugin serving the wiki to the app, compiled from website/ at build time:
 *   virtual:wiki       every page, for reading and searching (loaded when first needed)
 *   virtual:wiki-help  a short text per setting, for the `?` marks
 * Both load the language they are asked for, one of website/i18n/*.po, or English.
 * Dev picks up edits to the wiki's Markdown on the next page load.
 */
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import type { Plugin } from 'vite';
import { accountSettings, buildIndex } from '../search/index-plugin';
import { mapTexts, readPo } from '../../../../website/i18n/pages.mjs';
import { TAB_NAMES, compilePage, helpEntries, inLanguage, parseNav, slugOf, type WikiEntry, type WikiPage } from './compile';
import type { HelpEntry } from './help';

const ID = /^\0virtual:(wiki(?:-help)?)(?:\/(\w+))?$/;

export type Wiki = { pages: WikiPage[]; entries: WikiEntry[]; images: string[]; files: string[] };

/** The languages the wiki is translated into, as the app names them. */
export function languages(root: string): string[] {
	const folder = resolve(root, '../website/i18n');
	return (existsSync(folder) ? readdirSync(folder) : []).filter((f) => f.endsWith('.po')).map((f) => f.slice(0, -3)).sort();
}

/** Reads and compiles the wiki beside `root` (the frontend folder). Pages follow the wiki's sidebar. */
export function buildWiki(root: string, language?: string): Wiki {
	const site = resolve(root, '../website');
	const docs = join(site, 'src/content/docs/docs');
	const config = join(site, 'src/sidebar.mjs');
	if (!existsSync(docs) || !existsSync(config)) {
		throw new Error(`The web app includes the wiki, but ${docs} or ${config} is missing. Build from a full checkout.`);
	}
	const po = language ? join(site, 'i18n', `${language}.po`) : '';
	const texts = po ? readPo(readFileSync(po, 'utf8')) : new Map<string, string>();
	const word = (w: string) => texts.get(w) ?? w;
	const names = po ? appWords(root, language!) : new Map<string, string>();
	const nav = parseNav(readFileSync(config, 'utf8'));
	const order = nav.flatMap((g) => g.items.map((i) => ({ ...i, group: g.label })));
	const files = (readdirSync(docs, { recursive: true }) as string[]).filter((f) => /\.mdx?$/.test(f)).sort();
	const images: string[] = [];
	const entries: WikiEntry[] = [];
	const pages = files.map((name): WikiPage => {
		const file = join(docs, name);
		const source = readFileSync(file, 'utf8');
		const slug = slugOf(name.replace(/\\/g, '/'));
		const image = (src: string) => {
			if (/^https?:/.test(src)) return src;
			const path = resolve(dirname(file), src);
			if (!images.includes(path)) images.push(path);
			return `__WIKI_IMAGE_${images.indexOf(path)}__`;
		};
		let made = compilePage(source, slug, { image });
		if (po) made = inLanguage(made, compilePage(mapTexts(source, word), slug, { image, word, english: (w) => names.get(w.toLowerCase()) ?? w })) ?? made;
		entries.push(...made.entries);
		return { ...made.page, group: word(order.find((o) => o.slug === slug)?.group ?? 'More') };
	});
	const place = (p: WikiPage) => {
		const i = order.findIndex((o) => o.slug === p.slug);
		return i === -1 ? order.length : i;
	};
	pages.sort((a, b) => place(a) - place(b));
	return { pages, entries, images, files: [config, ...(po ? [po] : []), ...files.map((n) => join(docs, n))] };
}

/** The names of Settings and its tabs in `language`, back to English. */
function appWords(root: string, language: string): Map<string, string> {
	const file = resolve(root, `../cps/translations/${language}/LC_MESSAGES/webapp.po`);
	const texts = existsSync(file) ? readPo(readFileSync(file, 'utf8')) : new Map<string, string>();
	return new Map([...texts].filter(([english]) => TAB_NAMES.has(english.toLowerCase())).map(([english, to]) => [to.toLowerCase(), english]));
}

export function buildHelp(root: string, wiki = buildWiki(root)): HelpEntry[] {
	return helpEntries(wiki.entries, wiki.pages, [...buildIndex(root).settings, ...accountSettings(root)].map((s) => s.label));
}

export function wiki(): Plugin {
	let root = process.cwd();
	return {
		name: 'cwa-wiki',
		config: () => ({ server: { fs: { allow: ['..'] } } }),
		configResolved(config) {
			root = config.root;
		},
		resolveId(id) {
			return ID.test('\0' + id) ? '\0' + id : null;
		},
		load(id) {
			const asked = id.match(ID);
			if (!asked) return null;
			const [, what, language] = asked;
			if (!language) {
				const one = (l: string) => `${JSON.stringify(l)}: () => import(${JSON.stringify(`virtual:${what}/${l}`)})`;
				return `const languages = { ${['en', ...languages(root)].map(one).join(', ')} };\nexport const load = (language) => (languages[language] ?? languages.en)();\n`;
			}
			const built = buildWiki(root, language === 'en' ? undefined : language);
			for (const f of built.files) this.addWatchFile(f);
			if (what === 'wiki-help') return `export const help = ${JSON.stringify(buildHelp(root, built))};\n`;
			const imports = built.images.map((path, i) => `import i${i} from ${JSON.stringify(path + '?url')};\n`).join('');
			return (
				imports +
				`const images = [${built.images.map((_, i) => `i${i}`).join(', ')}];\n` +
				`export const pages = JSON.parse(${JSON.stringify(JSON.stringify(built.pages))}.replace(/__WIKI_IMAGE_(\\d+)__/g, (_, n) => images[n]));\n`
			);
		},
		handleHotUpdate({ file, server }) {
			if (!/[\\/]website[\\/].*\.(mdx?|mjs|po)$/.test(file)) return;
			for (const [id, mod] of server.moduleGraph.idToModuleMap) if (ID.test(id)) server.moduleGraph.invalidateModule(mod);
		}
	};
}
