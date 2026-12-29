// How a book looks as a spine on the shelf: colour, width and height are derived
// from its id and title (and page count, when known) so the same book always looks the same.

export interface SpineLook {
	bg: string;
	fg: string;
	width: number;
	height: number;
}

/** Cloth-binding colours with a readable ink for each. */
export const SPINE_PALETTE: [string, string][] = [
	['#c1543a', '#1a140a'],
	['#e0b04a', '#1a140a'],
	['#6c8fb8', '#0e1a17'],
	['#ede4cf', '#1a140a'],
	['#2f5d50', '#ede4cf'],
	['#8a3b4e', '#ede4cf'],
	['#d08b5b', '#1a140a'],
	['#3c4a6b', '#ede4cf'],
	['#a9b98a', '#1a140a'],
	['#5a4b7a', '#ede4cf']
];

function hash(value: string): number {
	let h = 2166136261;
	for (let i = 0; i < value.length; i++) {
		h ^= value.charCodeAt(i);
		h = Math.imul(h, 16777619);
	}
	return h >>> 0;
}

/** The names of the palette's colours, in the same order. */
export const SPINE_COLOR_NAMES = [
	{ label: 'Terracotta' },
	{ label: 'Mustard' },
	{ label: 'Dusty blue' },
	{ label: 'Cream' },
	{ label: 'Dark green' },
	{ label: 'Burgundy' },
	{ label: 'Tan' },
	{ label: 'Navy' },
	{ label: 'Sage' },
	{ label: 'Purple' }
];

/** Place in SPINE_PALETTE of a book's own colour. */
export function colorIndexFor(id: number | string, title = ''): number {
	return hash(`${id}:${title}`) % SPINE_PALETTE.length;
}

export function colorsFor(id: number | string, title = ''): [string, string] {
	return SPINE_PALETTE[colorIndexFor(id, title)];
}

/** Spine width range, in px at scale 1, for books with a page count. */
export const PAGE_WIDTH_MIN = 24;
export const PAGE_WIDTH_MAX = 64;
/** Books this long or longer get the widest spine. */
const PAGES_FOR_MAX = 1500;

/**
 * Width from a page count on calibre's own bookshelf curve: log base 3 of 1 + 2p/1500,
 * so short books still differ visibly while doorstops don't take over a shelf
 * (100 pages 29px, 300 36px, 500 43px, 1000 55px, 1500+ 64px).
 */
export function widthFromPages(pages: number, scale = 1): number {
	const f = Math.log(1 + 2 * Math.min(Math.max(pages, 0) / PAGES_FOR_MAX, 1)) / Math.log(3);
	return Math.round((PAGE_WIDTH_MIN + f * (PAGE_WIDTH_MAX - PAGE_WIDTH_MIN)) * scale);
}

/**
 * Height varies like real books. Width follows the page count when one is given
 * (calibre 9 counts pages); otherwise longer titles get slightly thicker spines.
 */
export function spineFor(id: number, title: string, scale = 1, pages: number | null = null): SpineLook {
	const h = hash(`${id}:${title}`);
	const [bg, fg] = SPINE_PALETTE[h % SPINE_PALETTE.length];
	const width =
		pages && pages > 0
			? widthFromPages(pages, scale)
			: Math.round((30 + Math.min(title.length, 30) * 0.6 + ((h >>> 4) % 10)) * scale);
	// A wide spread keeps the shelf ragged, as in the Night Shelf design.
	const height = Math.round((128 + ((h >>> 8) % 112)) * scale);
	return { bg, fg, width, height };
}

/** Last word of the first author: what fits at the foot of a spine. */
export function surname(authors: string[]): string {
	const first = authors[0] ?? '';
	return first.trim().split(/\s+/).pop() ?? '';
}

/**
 * Scripts whose characters stand upright in CSS `writing-mode: vertical-rl`
 * (`text-orientation: mixed`: Han, Hiragana, Katakana, Hangul, Bopomofo).
 * Adding `rotate-180` to such a spine turns every glyph upside down.
 */
const VERTICAL_SCRIPT = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\p{Script=Bopomofo}]/u;

/** True when any spine label contains CJK characters and should read top-to-bottom without `rotate-180`. */
export function isUprightSpine(...texts: (string | null | undefined)[]): boolean {
	return texts.some((t) => !!t && VERTICAL_SCRIPT.test(t));
}
