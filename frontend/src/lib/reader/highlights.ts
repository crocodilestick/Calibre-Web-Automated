// The highlighter: its colours, and turning a selection in the book into a highlight.
import type { Highlight } from '$api';
import type { Mark } from './marks';

/** foliate-js's colour names, which Readest shares and the KOReader plugin translates. */
export const HIGHLIGHT_COLORS = {
	yellow: { label: 'Yellow', ink: '#e5b32e' },
	green: { label: 'Green', ink: '#5fb05a' },
	blue: { label: 'Blue', ink: '#4d9ddb' },
	violet: { label: 'Violet', ink: '#a67bdc' },
	red: { label: 'Red', ink: '#e0625a' }
} as const;
export type HighlightColor = keyof typeof HIGHLIGHT_COLORS;
export const COLOR_NAMES = Object.keys(HIGHLIGHT_COLORS) as HighlightColor[];

// What other apps call theirs (KOReader, Kobo).
const NEAREST: Record<string, HighlightColor> = {
	purple: 'violet', pink: 'red', orange: 'yellow', olive: 'green', cyan: 'blue'
};

/** The swatch for a stored colour, or null for one this reader has no name for. */
export function swatchOf(color: string | null | undefined): HighlightColor | null {
	const c = (color ?? '').toLowerCase();
	return c in HIGHLIGHT_COLORS ? (c as HighlightColor) : (NEAREST[c] ?? null);
}

/** The colour to draw: a swatch's ink, an app's own hex, else yellow. */
export function inkOf(color: string | null | undefined): string {
	const swatch = swatchOf(color);
	if (swatch) return HIGHLIGHT_COLORS[swatch].ink;
	return color && /^#[0-9a-f]{6}$/i.test(color) ? color : HIGHLIGHT_COLORS.yellow.ink;
}

const KEY = 'cwa.reader.highlight-color';

/** The colour used last, for a note made straight from a selection. */
export function lastColor(): HighlightColor {
	try {
		return swatchOf(localStorage.getItem(KEY)) ?? 'yellow';
	} catch {
		return 'yellow';
	}
}

export function rememberColor(color: HighlightColor) {
	try {
		localStorage.setItem(KEY, color);
	} catch {
		// Private browsing: the next note starts yellow.
	}
}

// Without a place, a few words would be marked wherever they first appear.
const MIN_SEARCHED = 20;

/** The marks to draw for a book's highlights. */
export function toMarks(items: Highlight[]): Mark[] {
	return items.filter((h) => h.cfi || !h.id || h.text.length >= MIN_SEARCHED).map(toMark);
}

export function toMark(h: Highlight): Mark {
	return {
		id: h.id,
		text: h.text,
		note: h.note,
		cfi: h.cfi,
		source: h.source,
		color: h.color,
		style: h.style,
		editable: h.editable
	};
}

/** Words selected in the book. */
export interface Selected {
	cfi: string;
	text: string;
	/** Where they are on screen, in window coordinates. */
	box: { left: number; right: number; top: number; bottom: number };
	/** Selected with a finger: the handles hang below the box. */
	touch?: boolean;
}

/**
 * The selection without the space around it, both ends inside text. A triple click ends
 * at the start of the next paragraph, and KOReader can only place an end inside text.
 */
export function trimRange(range: Range): Range | null {
	const doc = range.startContainer.ownerDocument;
	if (!doc) return null;
	const walker = doc.createTreeWalker(range.commonAncestorContainer, NodeFilter.SHOW_TEXT);
	let start: [Text, number] | null = null;
	let end: [Text, number] | null = null;
	const root = range.commonAncestorContainer;
	for (let n: Node | null = root.nodeType === Node.TEXT_NODE ? root : walker.nextNode(); n; n = walker.nextNode()) {
		const node = n as Text;
		if (!range.intersectsNode(node)) continue;
		const from = node === range.startContainer ? range.startOffset : 0;
		const to = node === range.endContainer ? range.endOffset : node.length;
		const words = node.data.slice(from, to);
		if (!words.trim()) continue;
		start ??= [node, from + words.length - words.trimStart().length];
		end = [node, from + words.trimEnd().length];
	}
	if (!start || !end) return null;
	const out = doc.createRange();
	out.setStart(...start);
	out.setEnd(...end);
	return out;
}
