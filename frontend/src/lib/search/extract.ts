/**
 * Builds the search bar's index of app pages and settings from the pages' own source,
 * so a setting added, renamed or reworded on its page shows up in search without a
 * second list to keep in step. Runs at build time (see index-plugin.ts); pure string
 * work here so it can be unit tested.
 *
 * It reads the conventions the settings pages already follow:
 *   - <Section title="…" description="…"> and snippets that wrap a <Section>
 *   - snippets that render one setting, called as {@render toggle('key', 'Label', 'Hint')}
 *   - <Toggle label="…" hint="…" />
 *   - <CwaSection title="…"> and the CWA setting fields, <CwaToggle key="…" label="…" hint="…" />
 *   - the server configuration fields, <ConfigText key="…" label="…" hint="…" /> and its siblings
 *   - <label …>Label …, <legend>Label</legend>, <p class="text-sm">Label</p>, each with the
 *     small grey hint (text-xs) that follows it
 *   - <h3 class="eyebrow">Group</h3> subheadings
 *   - a <label data-search="skip"> is left out
 *   - { title: '…', description: '…' } section lists in the script
 */

export type IndexedPage = { path: string; title: string };
export type IndexedSetting = {
	label: string;
	description: string;
	section: string;
	path: string;
	page: string;
	key?: string;
};
export type SourceFile = { file: string; source: string };

const STRING = /'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"|`([^`$]*)`/g;

const ENTITIES: Record<string, string> = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };

export function clean(text: string): string {
	return text
		.replace(/&(\w+);/g, (m, name) => ENTITIES[name] ?? m)
		.replace(/\\(['"])/g, '$1')
		.replace(/\s+/g, ' ')
		.trim()
		.replace(/[:…]$/, '')
		.trim();
}

/** The route path a +page.svelte file serves, or null for dynamic routes. */
export function routePath(file: string): string | null {
	const rel = file.replace(/\\/g, '/').replace(/^.*?src\/routes\//, '').replace(/\/?\+page\.svelte$/, '');
	if (rel.includes('[')) return null;
	const parts = rel.split('/').filter((p) => p && !/^\(.*\)$/.test(p));
	return '/' + parts.join('/');
}

/** The page's <title>, without the " · Admin" style suffix. */
export function pageTitle(source: string): string | null {
	const m = source.match(/<svelte:head>[\s\S]*?<title>([^<{]+)<\/title>/);
	return m ? clean(m[1].split(' · ')[0]) : null;
}

function strings(args: string): string[] {
	return [...args.matchAll(STRING)].map((m) => m[1] ?? m[2] ?? m[3] ?? '');
}

function attr(tag: string, name: string): string | null {
	const m = tag.match(new RegExp(`\\b${name}="([^"{]*)"`));
	return m ? clean(m[1]) : null;
}

/** Snippets defined in the file: does each one wrap a Section, a setting, or neither? */
function snippetKinds(markup: string): Map<string, 'section' | 'setting'> {
	const kinds = new Map<string, 'section' | 'setting'>();
	for (const m of markup.matchAll(/\{#snippet\s+(\w+)\(([\s\S]*?)\)\}([\s\S]*?)\{\/snippet\}/g)) {
		const body = m[3];
		if (/<Section\b/.test(body)) kinds.set(m[1], 'section');
		else if (/<(Toggle|label|legend|select|input|RankList)\b/.test(body)) kinds.set(m[1], 'setting');
	}
	return kinds;
}

/** The small grey hint right after a label: the first text-xs element within reach. */
function hintAfter(markup: string, from: number, until = 400): string {
	const rest = markup.slice(from, from + until);
	const m = rest.match(/<(?:p|span)\b[^>]*class="([^"]*\btext-xs\b[^"]*)"[^>]*>([^<{]+)/);
	if (!m || m.index === undefined) return '';
	// Stop at the next label: its hint isn't ours.
	const next = rest.search(/<(label|legend|Toggle|Section|Cwa\w+|Config\w+)\b|\{@render\b/);
	if (next !== -1 && next < m.index) return '';
	// Error messages share the look; they aren't descriptions.
	return /\btext-danger\b/.test(m[1]) ? '' : clean(m[2]);
}

/** Settings and sections in one page or component file, in source order. */
export function extractSettings(source: string, path: string, page: string): IndexedSetting[] {
	const out: IndexedSetting[] = [];
	const script = source.match(/<script\b[^>]*>([\s\S]*?)<\/script>/)?.[1] ?? '';
	const markup = source.replace(/<script\b[\s\S]*?<\/script>/g, '').replace(/<style\b[\s\S]*?<\/style>/g, '');
	const kinds = snippetKinds(markup);
	// Snippet bodies hold placeholders only; the calls carry the text.
	const body = markup.replace(/\{#snippet\b[\s\S]*?\{\/snippet\}/g, (s) => ' '.repeat(s.length));

	let section = '';
	let group = '';
	const add = (label: string, description = '', key?: string) => {
		label = clean(label);
		if (label.length < 2 || /^[^A-Za-z]*$/.test(label)) return;
		const where = group ? `${section} · ${group}` : section;
		const dup = out.find((e) => e.label === label && e.section === where);
		if (dup) {
			dup.description ||= clean(description);
			return;
		}
		out.push({ label, description: clean(description), section: where, path, page, ...(key ? { key } : {}) });
	};
	const addSection = (title: string, description = '') => {
		section = clean(title);
		group = '';
		const dup = out.find((e) => e.label === section && e.section === '');
		if (dup) dup.description ||= clean(description);
		else if (section.length >= 2) out.push({ label: section, description: clean(description), section: '', path, page });
	};

	for (const m of script.matchAll(/\btitle:\s*'([^']+)',\s*description:\s*'([^']+)'/g)) {
		addSection(m[1], m[2]);
		section = '';
	}

	const PATTERN = new RegExp(
		[
			/<(?:Cwa)?Section\b[^>]*>/.source,
			/\{@render\s+(\w+)\(([\s\S]*?)\)\}/.source,
			/<(?:Cwa(?:Toggle|Number|Select|Formats|Schedule)|Config(?:Text|Number|Secret|Path|Formats)|Toggle)\b[^>]*?\/?>/.source,
			/<label\b[^>]*>\s*(?:<span\b[^>]*>\s*)*([^<{]+)/.source,
			/<legend\b[^>]*>([^<{]+)(?:<WikiHelp[^>]*>)?<\/legend>/.source,
			/<p class="text-sm">([^<{]+)(?:<WikiHelp[^>]*>)?<\/p>/.source,
			/<h3\b[^>]*class="[^"]*\beyebrow\b[^"]*"[^>]*>([^<{]+)<\/h3>/.source
		]
			.map((s) => `(${s})`)
			.join('|'),
		'g'
	);

	for (const m of body.matchAll(PATTERN)) {
		const [whole] = m;
		const end = (m.index ?? 0) + whole.length;
		if (whole.startsWith('<Section') || whole.startsWith('<CwaSection')) {
			const title = attr(whole, 'title');
			if (title) addSection(title, attr(whole, 'description') ?? '');
		} else if (whole.startsWith('{@render')) {
			const name = m[3];
			const args = strings(m[4]);
			const kind = kinds.get(name);
			if (kind === 'section' && args.length >= 2) {
				addSection(args[1], args[2] ?? '');
			} else if (kind === 'setting' && args.length >= 2 && /^[a-z0-9_]+$/.test(args[0])) {
				const hint = args.slice(2).find((s) => s.length > 20 && s.includes(' ')) ?? '';
				add(args[1], hint, args[0]);
			}
		} else if (whole.startsWith('<Toggle') || whole.startsWith('<Cwa') || whole.startsWith('<Config')) {
			const label = attr(whole, 'label');
			if (label) add(label, attr(whole, 'hint') ?? '', attr(whole, 'key') ?? undefined);
		} else if (whole.startsWith('<label')) {
			// Confirmation inputs and the like are not settings.
			if (!whole.includes('data-search="skip"')) add(m[7], hintAfter(body, end));
		} else if (whole.startsWith('<legend')) {
			add(m[9], hintAfter(body, end));
		} else if (whole.startsWith('<p')) {
			add(m[11], hintAfter(body, end, 200));
		} else if (whole.startsWith('<h3')) {
			group = clean(m[13]);
		}
	}
	return out;
}

/** Imports of other settings components that a file renders. */
export function componentImports(source: string): string[] {
	return [...source.matchAll(/import\s+\w+\s+from\s+'\$lib\/components\/((?:admin|settings)\/\w+\.svelte)'/g)].map(
		(m) => m[1]
	);
}
