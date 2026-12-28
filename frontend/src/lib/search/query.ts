/**
 * What the search bar's text asks for, and how local entries (pages, settings,
 * shelves) rank against it. Pure functions; the component wires them up.
 */

export type Scope = 'books' | 'authors' | 'series' | 'tags' | 'publishers' | 'shelves' | 'settings' | 'pages' | 'wiki' | 'get';

export type Command = {
	scope: Scope;
	name: string;
	aliases: string[];
	label: string;
	hint: string;
};

/** The "/" filters, in the order the list shows them. */
export const COMMANDS: Command[] = [
	{ scope: 'books', name: 'books', aliases: ['book', 'b'], label: 'Books', hint: 'Titles and authors' },
	{ scope: 'authors', name: 'authors', aliases: ['author', 'a'], label: 'Authors', hint: 'Writers in the library' },
	{ scope: 'series', name: 'series', aliases: [], label: 'Series', hint: 'Book series' },
	{ scope: 'tags', name: 'tags', aliases: ['tag', 'genres', 'genre'], label: 'Tags', hint: 'Tags and genres' },
	{ scope: 'publishers', name: 'publishers', aliases: ['publisher'], label: 'Publishers', hint: 'Publishing houses' },
	{ scope: 'shelves', name: 'shelves', aliases: ['shelf', 'magic'], label: 'Shelves', hint: 'Your shelves and magic shelves' },
	{ scope: 'settings', name: 'settings', aliases: ['setting', 'set', 'config', 'admin'], label: 'Settings', hint: 'Every setting, with its description' },
	{ scope: 'pages', name: 'pages', aliases: ['page', 'go', 'goto'], label: 'Pages', hint: 'Jump to a part of the app' },
	{ scope: 'wiki', name: 'wiki', aliases: ['help', 'docs', 'doc', 'how'], label: 'Wiki', hint: 'How things work, and what each setting does' },
	{ scope: 'get', name: 'get', aliases: ['download', 'fetch', 'request'], label: 'Download sources', hint: 'Find books to fetch into the library' }
];

/** The scopes the server answers; the rest are searched in the browser. */
export const REMOTE_SCOPES = ['books', 'authors', 'series', 'tags', 'publishers'] as const;
export type RemoteScope = (typeof REMOTE_SCOPES)[number];

export type Parsed =
	/** "/", "/se": pick a filter. `partial` is what follows the slash. */
	| { mode: 'commands'; partial: string }
	/** "/settings formats": one scope only. */
	| { mode: 'scoped'; command: Command; term: string }
	/** Plain text: every scope. */
	| { mode: 'all'; term: string };

/** Commands whose name or an alias starts with `partial`, exact matches first. */
export function matchCommands(partial: string, available: Command[] = COMMANDS): Command[] {
	const p = partial.toLowerCase();
	const exact = available.filter((c) => c.name === p || c.aliases.includes(p));
	const prefix = available.filter(
		(c) => !exact.includes(c) && [c.name, ...c.aliases].some((n) => n.startsWith(p))
	);
	return [...exact, ...prefix];
}

export function parseQuery(input: string, available: Command[] = COMMANDS): Parsed {
	const text = input.replace(/^\s+/, '');
	if (!text.startsWith('/')) return { mode: 'all', term: text.trim() };
	const m = text.match(/^\/(\S*)(\s+([\s\S]*))?$/);
	const word = m?.[1] ?? '';
	if (m?.[2] === undefined) return { mode: 'commands', partial: word };
	const [command] = matchCommands(word, available);
	// "/xyz term" with no such filter: keep offering filters rather than guessing.
	if (!command) return { mode: 'commands', partial: word };
	return { mode: 'scoped', command, term: (m[3] ?? '').trim() };
}

/** Lowercase, drop accents. */
export function fold(text: string): string {
	return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
}

/** Small words that would match half of every description. */
const STOPWORDS = new Set(['a', 'an', 'and', 'the', 'of', 'to', 'in', 'on', 'for', 'or', 'is', 'it', 'by', 'my', 'at', 'be']);

/**
 * Search words, folded, with a plural "s" dropped so "formats" finds "Target format",
 * and without stop words ("the" alone finds nothing here; the books search has it).
 */
export function tokens(term: string): string[] {
	return [
		...new Set(
			fold(term)
				.split(/[\s,]+/)
				.filter((w) => w && !STOPWORDS.has(w))
				.map((w) => (w.length > 3 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w))
		)
	];
}

export type Field = { text: string; weight: number };

/**
 * How well `fields` match `term`: 0 when any word is missing from every field. A word
 * counts more at the start of a word, and most in heavy fields (the label); the whole
 * term at the start of the first field adds a bonus.
 */
export function score(term: string, fields: Field[]): number {
	const words = tokens(term);
	if (!words.length) return 0;
	const folded = fields.map((f) => ({ text: fold(f.text), weight: f.weight }));
	let total = 0;
	for (const w of words) {
		let best = 0;
		for (const f of folded) {
			const at = f.text.indexOf(w);
			if (at === -1) continue;
			const wordStart = at === 0 || /[^\p{L}\p{N}]/u.test(f.text[at - 1]) || startsWord(f.text, w);
			best = Math.max(best, f.weight * (wordStart ? 1 : 0.5));
		}
		if (!best) return 0;
		total += best;
	}
	const head = folded[0]?.text ?? '';
	const whole = fold(term.trim());
	if (head === whole) total += 6;
	else if (head.startsWith(whole)) total += 4;
	return total;
}

function startsWord(text: string, word: string): boolean {
	return new RegExp(`(^|[^\\p{L}\\p{N}])${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`, 'u').test(text);
}

/** Items ranked by score, non-matches dropped; ties keep their order. */
export function rank<T>(items: T[], term: string, fields: (item: T) => Field[]): T[] {
	return items
		.map((item, i) => ({ item, i, s: score(term, fields(item)) }))
		.filter((r) => r.s > 0)
		.sort((a, b) => b.s - a.s || a.i - b.i)
		.map((r) => r.item);
}
