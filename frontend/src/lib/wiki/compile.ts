/**
 * Turns the wiki's Markdown (website/src/content/docs/docs) into what the app shows: pages
 * cut into sections, and a short entry for each setting the wiki explains. Runs at build
 * time (see plugin.ts), so the app carries the wiki of its own version and needs no
 * internet to show it. No file access here, so it can be unit tested.
 *
 * Settings are matched by their label, the way the wiki already names them:
 *   - a table row whose first cell is the label
 *   - a list item or paragraph that starts with the label in bold
 *   - a heading that is the label
 *   - failing those, the sentence that mentions the label in bold
 */
import GithubSlugger from 'github-slugger';
import { Marked, type Token, type Tokens } from 'marked';
import { PAGES_FOR, normLabel, type HelpEntry } from './help';

export type WikiSection = { id: string; title: string; level: number; html: string };
export type WikiPage = { slug: string; title: string; description: string; group: string; sections: WikiSection[] };
/** What the wiki says about one setting. `id` is the section it stands in ('' for the page's top), `at` the paragraph, item or row. */
export type WikiEntry = { label: string; text: string; slug: string; id: string; kind: 'entry' | 'heading' | 'mention'; at: number };
export type NavGroup = { label: string; items: { label: string; slug: string }[] };

type Resolve = {
	image: (src: string, slug: string) => string;
	/** For a translated page: a word of the app or the wiki in the page's language, and back. */
	word?: (english: string) => string;
	english?: (word: string) => string;
};

const DOCS = /^\/docs(?:\/|$)/;

/** 'docs/settings/index.md' and '/docs/settings/#x' both name the page 'settings'. */
export function slugOf(path: string): string {
	return path
		.replace(/[?#].*$/, '')
		.replace(/^\/?(docs\/)?/, '')
		.replace(/\.mdx?$/, '')
		.replace(/(^|\/)index$/, '')
		.replace(/\/$/, '');
}

/** The sidebar in website/src/sidebar.mjs (`SIDEBAR = [...]`; older sites: `sidebar:` in
 * astro.config.mjs): the wiki's groups and pages, in order. */
export function parseNav(config: string): NavGroup[] {
	const groups: NavGroup[] = [];
	const at = config.indexOf('SIDEBAR = ');
	const sidebar = config.slice(at >= 0 ? at : config.indexOf('sidebar:'));
	for (const m of sidebar.matchAll(/label:\s*'([^']+)'(?:,\s*slug:\s*'([^']+)')?/g)) {
		if (m[2]) groups.at(-1)?.items.push({ label: m[1], slug: slugOf(m[2]) });
		else groups.push({ label: m[1], items: [] });
	}
	return groups;
}

function frontmatter(source: string): { data: Record<string, string>; body: string } {
	const m = source.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?/);
	const data: Record<string, string> = {};
	for (const line of (m?.[1] ?? '').split(/\r?\n/)) {
		const kv = line.match(/^(\w+):\s*(.*)$/);
		if (kv) data[kv[1]] = kv[2].trim().replace(/^(["'])([\s\S]*)\1$/, '$2').replace(/\\"/g, '"');
	}
	return { data, body: m ? source.slice(m[0].length) : source };
}

/** MDX imports and Starlight's layout tags mean nothing here; what they wrap stays. */
function plainMarkdown(body: string): string {
	let fenced = false;
	return body
		.split(/\r?\n/)
		.filter((line) => {
			if (/^\s*```/.test(line)) fenced = !fenced;
			return fenced || !/^import\s.+from\s.+;?$|^\s*<\/?[A-Z]\w*[^>]*>\s*$/.test(line);
		})
		.join('\n');
}

const escape = (t: string) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const unescape = (t: string) =>
	t.replace(/&(lt|gt|quot|#39|amp);/g, (_, n: string) => ({ lt: '<', gt: '>', quot: '"', '#39': "'", amp: '&' })[n]!);

export function textOf(html: string): string {
	return unescape(html.replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').replace(/ ([.,;:!?)])/g, '$1').replace(/\( /g, '(').trim();
}

const ASIDES: Record<string, string> = { note: 'Note', tip: 'Tip', caution: 'Caution', danger: 'Danger' };

/** Settings tabs by the names the wiki uses, for "Settings → Kobo" links into the app. */
export const APP_TABS: Record<string, string> = {
	users: '/admin/users',
	'sign-in': '/admin/sign-in',
	libraries: '/admin/libraries',
	import: '/admin/import',
	metadata: '/admin/metadata',
	review: '/admin/review',
	duplicates: '/admin/duplicates',
	integrations: '/admin/integrations',
	hardcover: '/admin/hardcover',
	kobo: '/admin/kobo',
	koreader: '/settings/koreader',
	'email server': '/admin/mail',
	'view defaults': '/admin/view',
	tasks: '/admin/tasks',
	updates: '/admin/updates',
	maintenance: '/admin/maintenance',
	logs: '/admin/logs',
	server: '/admin/server',
	'cwa stats': '/admin/stats',
	support: '/admin/support'
};
const SUB_TABS: Record<string, string> = {
	'sign-in/registration': '/admin/sign-in/registration',
	'sign-in/security': '/admin/sign-in/security',
	'libraries/folders and files': '/admin/libraries/folders',
	'import/conversion': '/admin/import/conversion',
	'import/backups': '/admin/import/backups',
	'duplicates/settings': '/admin/duplicates/settings',
	'koreader/with the cwa plugin': '/settings/koreader',
	'koreader/without the plugin': '/settings/koreader/manual',
	'koreader/readest and other apps': '/settings/koreader/apps',
	'koreader/your devices': '/settings/koreader/devices',
	'integrations/calibre plugins': '/admin/integrations/plugins',
	'integrations/notifications': '/admin/integrations/notifications'
};

/** What stands before the last part of such a path, in lower case. */
export const TAB_NAMES = new Set(['settings', ...Object.keys(APP_TABS), ...Object.keys(SUB_TABS).map((k) => k.split('/')[1])]);

/** "Settings → Kobo → Port for download links" as an address in the app, or null. `english` reads a translated path. */
export function appPath(text: string, english = (word: string) => word): string | null {
	const parts = text.split(/\s*[→›]\s*/).map((p) => p.trim());
	const [root, tab] = parts.map(english);
	const rest = parts.slice(2);
	if (root !== 'Settings' || !tab) return null;
	const key = tab.toLowerCase();
	const path = APP_TABS[key];
	if (!path) return null;
	if (!rest.length) return path;
	const sub = SUB_TABS[`${key}/${english(rest[0]).toLowerCase()}`];
	const target = sub ? rest[1] : rest[0];
	return (sub ?? path) + (target ? `#find=${encodeURIComponent(target)}` : '');
}

export function compilePage(source: string, slug: string, resolve: Resolve): { page: Omit<WikiPage, 'group'>; entries: WikiEntry[]; said: string[] } {
	const { data, body } = frontmatter(source);
	const slugger = new GithubSlugger();
	const word = resolve.word ?? ((w: string) => w);
	const marked = new Marked({
		gfm: true,
		extensions: [
			{
				name: 'aside',
				level: 'block',
				start: (src: string) => src.match(/^:::/m)?.index,
				tokenizer(src: string) {
					const m = src.match(/^:::(\w+)(?:\[([^\]]*)\])?[ \t]*\n([\s\S]*?)\n:::[ \t]*(?:\n|$)/);
					if (!m) return undefined;
					return { type: 'aside', raw: m[0], kind: m[1], title: m[2] || word(ASIDES[m[1]] ?? 'Note'), tokens: this.lexer.blockTokens(m[3], []) };
				},
				renderer(token) {
					return `<aside class="wiki-${escape(token.kind)}"><p class="wiki-aside-title">${escape(token.title)}</p>${this.parser.parse(token.tokens ?? [])}</aside>`;
				}
			}
		],
		renderer: {
			link({ href, tokens }: Tokens.Link) {
				const inner = this.parser.parseInline(tokens);
				if (href.startsWith('#')) return `<a href="${escape(href)}" data-wiki="${escape(slug + href)}">${inner}</a>`;
				if (DOCS.test(href)) return `<a href="${escape(href)}" data-wiki="${escape(slugOf(href) + (href.match(/#.*$/)?.[0] ?? ''))}">${inner}</a>`;
				return `<a href="${escape(href)}" target="_blank" rel="noopener noreferrer">${inner}</a>`;
			},
			image({ href, text }: Tokens.Image) {
				return `<img src="${escape(resolve.image(href, slug))}" alt="${escape(text)}" loading="lazy">`;
			},
			strong({ tokens }: Tokens.Strong) {
				const inner = this.parser.parseInline(tokens);
				const to = appPath(textOf(inner), resolve.english);
				return to ? `<strong data-app="${escape(to)}">${inner}</strong>` : `<strong>${inner}</strong>`;
			},
			table(token: Tokens.Table) {
				const cell = (c: Tokens.TableCell, tag: string) => `<${tag}>${this.parser.parseInline(c.tokens)}</${tag}>`;
				const row = (cells: Tokens.TableCell[], tag: string) => `<tr>${cells.map((c) => cell(c, tag)).join('')}</tr>`;
				return `<div class="wiki-table" tabindex="0" role="region" aria-label="Table"><table><thead>${row(token.header, 'th')}</thead><tbody>${token.rows.map((r) => row(r, 'td')).join('')}</tbody></table></div>`;
			}
		}
	});

	const sections: WikiSection[] = [];
	const entries: WikiEntry[] = [];
	/** Each paragraph, item or row as text; entries point here with `at`. */
	const said: string[] = [];
	let block: Token[] = [];
	let current = { id: '', title: data.title ?? slug, level: 1 };
	const inline = (tokens: Token[] | undefined) => textOf(marked.Parser.parseInline(tokens ?? [], marked.defaults));

	const flush = () => {
		if (!block.length && current.level === 1) return;
		sections.push({ ...current, html: marked.Parser.parse(block, marked.defaults).trim() });
		collect(block, true);
		block = [];
	};
	const add = (label: string, text: string, kind: WikiEntry['kind']) => {
		if (label.trim() && text.trim()) entries.push({ label: label.trim(), text: text.trim(), slug, id: current.id, kind, at: said.length - 1 });
	};
	/** "**Label:** what it does" and "**Label** does this", as a list item or a paragraph. */
	const lead = (tokens: Token[] | undefined) => {
		const list = tokens ?? [];
		const first = list[0];
		const whole = inline(list);
		said.push(whole);
		if (first?.type === 'strong') {
			const bold = inline((first as Tokens.Strong).tokens);
			const after = inline(list.slice(1)).replace(/^[:：]\s*/, '');
			// "Label: text" drops the label, which the popup shows already; a sentence keeps it.
			const named = /[:：]$/.test(bold) || /^[:：]/.test(inline(list.slice(1)));
			if (named) said[said.length - 1] = after;
			for (const label of bold.replace(/[:：]$/, '').split(/\s*\/\s*/)) add(label, named ? after : whole, 'entry');
		}
		for (const t of list) {
			if (t.type !== 'strong' || t === first) continue;
			const bold = inline((t as Tokens.Strong).tokens);
			add(bold.replace(/[:：]$/, '').split(/\s*[→›]\s*/).at(-1)!, sentenceWith(whole, bold), 'mention');
		}
	};
	const collect = (tokens: Token[], top = false) => {
		// A heading is explained by its first words, wherever they stand.
		let heading = top && current.level > 1;
		for (const t of tokens) {
			if (t.type === 'paragraph' || t.type === 'text') {
				const inner = (t as Tokens.Paragraph).tokens;
				if (heading) {
					said.push(inline(inner));
					add(current.title, inline(inner), 'heading');
				}
				heading = false;
				lead(inner);
			} else if (t.type === 'list') {
				const first = (t as Tokens.List).items[0]?.tokens[0] as Tokens.Text | undefined;
				if (heading && first) {
					said.push(inline(first.tokens));
					add(current.title, inline(first.tokens), 'heading');
				}
				heading = false;
				for (const item of (t as Tokens.List).items) collect(item.tokens);
			} else if (t.type === 'table') {
				const table = t as Tokens.Table;
				for (const row of table.rows) {
					const label = inline(row[0].tokens);
					const text = row.slice(1).map((c) => inline(c.tokens)).join(' ');
					said.push(text);
					add(label, text, 'entry');
					if (label.includes(',')) for (const part of label.split(/,\s*/)) add(part, text, 'entry');
				}
			} else if (t.type === 'aside') collect((t as Tokens.Generic).tokens ?? []);
		}
	};

	for (const token of marked.lexer(plainMarkdown(body))) {
		if (token.type === 'heading' && (token as Tokens.Heading).depth <= 3) {
			flush();
			const title = inline((token as Tokens.Heading).tokens);
			current = { id: slugger.slug(title), title, level: (token as Tokens.Heading).depth };
		} else if (token.type !== 'space') block.push(token);
	}
	flush();
	return { page: { slug, title: data.title ?? slug, description: data.description ?? '', sections }, entries, said };
}

type Compiled = ReturnType<typeof compilePage>;

/**
 * A page compiled from its translation, made to fit the English one: the sections keep their
 * English ids, so links and `?` marks work in every language, and what is said about a setting
 * still goes by the English label, which is what the app looks up. Null when the two don't have
 * the same parts.
 */
export function inLanguage(english: Compiled, translated: Compiled): Compiled | null {
	const sections = english.page.sections;
	if (translated.page.sections.length !== sections.length || translated.said.length !== english.said.length) return null;
	const text = (e: WikiEntry) => {
		const same = (list: WikiEntry[]) => list.filter((x) => x.at === e.at && x.kind === e.kind);
		const [here, there] = [same(english.entries), same(translated.entries)];
		return (here.length === there.length ? there[here.indexOf(e)].text : '') || translated.said[e.at] || e.text;
	};
	return {
		page: { ...translated.page, sections: translated.page.sections.map((s, i) => ({ ...s, id: sections[i].id })) },
		entries: english.entries.map((e) => ({ ...e, text: text(e) })),
		said: translated.said
	};
}

/** The sentence holding `phrase`, for a snippet that starts where it should. */
export function sentenceWith(text: string, phrase: string): string {
	const at = text.indexOf(phrase);
	if (at === -1) return text;
	const start = Math.max(0, ...[...text.slice(0, at + 1).matchAll(/[.!?] (?=[\p{Lu}"“„«])|[。！？]/gu)].map((m) => m.index + m[0].length));
	const end = text.slice(at + phrase.length).search(/[.!?](?= |$)|[。！？]/);
	return text.slice(start, end === -1 ? undefined : at + phrase.length + end + 1);
}

/** A snippet short enough for a popup: whole sentences where they fit. */
export function snippet(text: string, max = 260): string {
	if (text.length <= max) return text;
	const cut = text.slice(0, max);
	const stop = Math.max(...['. ', '? ', '。', '？'].map((end) => cut.lastIndexOf(end)));
	return stop > max * 0.4 ? cut.slice(0, stop + 1) : cut.slice(0, cut.includes(' ', max * 0.4) ? cut.lastIndexOf(' ') : max).replace(/[,;:]$/, '') + '…';
}

/**
 * The entries the `?` marks may show: on pages that stand for a settings page, everything
 * the wiki defines, plus passing mentions of labels in `wanted` (the app's settings).
 */
export function helpEntries(entries: WikiEntry[], pages: Pick<WikiPage, 'slug' | 'title' | 'sections'>[], wanted: Iterable<string>): HelpEntry[] {
	const slugs = new Set(Object.values(PAGES_FOR).flat());
	const labels = new Set([...wanted].map(normLabel));
	const KIND = { entry: 0, heading: 1, mention: 2 };
	const seen = new Set<string>();
	const out: HelpEntry[] = [];
	for (const e of [...entries].sort((a, b) => KIND[a.kind] - KIND[b.kind])) {
		const key = `${e.slug}|${normLabel(e.label)}`;
		if (!slugs.has(e.slug) || seen.has(key) || e.label.length > 80) continue;
		if (e.kind === 'mention' && !labels.has(normLabel(e.label))) continue;
		seen.add(key);
		const page = pages.find((p) => p.slug === e.slug);
		const section = page?.sections.find((x) => x.id === e.id);
		const title = !page ? '' : section && section.level > 1 ? `${page.title} › ${section.title}` : page.title;
		const text = snippet(e.text);
		out.push({ label: e.label, text: text[0].toUpperCase() + text.slice(1), slug: e.slug, id: e.id, title });
	}
	return out;
}
