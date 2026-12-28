// The words of a PDF page, as PDF.js lays them over its picture: one span for each run of
// text and a <br> at each line's end. A place is a page and two counts of characters in
// that text: "page:12:340-385", or "page:12:340-13:20" when it runs onto another page.
import { pieces } from './touch-select';

export interface PageText {
	text: string;
	/** Where a line ends, as offsets in `text`, which has no line ends itself. */
	breaks: number[];
	nodes: Text[];
	/** Each node's offset in `text`. */
	starts: number[];
}

export interface PdfPlace {
	first: number;
	start: number;
	last: number;
	end: number;
}

export interface Box {
	left: number;
	top: number;
	right: number;
	bottom: number;
}

export function readPlace(place: string | null | undefined): PdfPlace | null {
	const m = place?.match(/^page:(\d+):(\d+)-(?:(\d+):)?(\d+)$/);
	return m ? { first: Number(m[1]), start: Number(m[2]), last: Number(m[3] ?? m[1]), end: Number(m[4]) } : null;
}

export function writePlace({ first, start, last, end }: PdfPlace): string {
	return `page:${first}:${start}-${last === first ? '' : `${last}:`}${end}`;
}

/** A text layer's words. Not worth keeping: a search splits the nodes. */
export function readLayer(layer: Element): PageText {
	const walker = layer.ownerDocument.createTreeWalker(layer, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
	const out: PageText = { text: '', breaks: [], nodes: [], starts: [] };
	for (let n = walker.nextNode(); n; n = walker.nextNode()) {
		if (n.nodeType === Node.TEXT_NODE) {
			out.nodes.push(n as Text);
			out.starts.push(out.text.length);
			out.text += (n as Text).data;
		} else if ((n as Element).localName === 'br') out.breaks.push(out.text.length);
	}
	return out;
}

export function rangeOf(page: PageText, start: number, end: number): Range | null {
	const { nodes, starts, text } = page;
	if (!nodes.length || start >= end || end > text.length) return null;
	const range = nodes[0].ownerDocument.createRange();
	const from = starts.findLastIndex((s) => s <= start);
	const to = starts.findLastIndex((s) => s < end);
	range.setStart(nodes[from], start - starts[from]);
	range.setEnd(nodes[to], end - starts[to]);
	return range;
}

/** The part of a page's text that a range covers, without the space around it. */
export function partOf(page: PageText, range: Range): [number, number] | null {
	let start = -1;
	let end = -1;
	page.nodes.forEach((n, i) => {
		if (!range.intersectsNode(n)) return;
		const from = page.starts[i] + (n === range.startContainer ? range.startOffset : 0);
		const to = page.starts[i] + (n === range.endContainer ? range.endOffset : n.length);
		if (start < 0) start = from;
		end = to;
	});
	if (start < 0) return null;
	const words = page.text.slice(start, end);
	if (!words.trim()) return null;
	return [start + words.length - words.trimStart().length, start + words.trimEnd().length];
}

/** Text with its line ends back in. */
function lined(text: string, breaks: number[], start: number, end: number): string {
	let out = '';
	let last = start;
	for (const x of breaks) {
		if (x <= last || x >= end) continue;
		out += text.slice(last, x) + '\n';
		last = x;
	}
	return out + text.slice(last, end);
}

/** Text as it reads: lines run on, words cut by a line's end whole again. */
export function flowing(lines: string): string {
	return lines
		.replace(/[\ufb00-\ufb06]/g, (c) => c.normalize('NFKC')) // joined letters, such as fi
		.replace(/(\p{L})[-\u2010\u00ad]\s*\n\s*(?=\p{Ll})/gu, '$1')
		.replace(/\u00ad/g, '')
		.replace(/\s+/g, ' ')
		.trim();
}

export const wordsIn = ({ text, breaks }: Pick<PageText, 'text' | 'breaks'>, start: number, end: number) => flowing(lined(text, breaks, start, end));

/** Where each word and mark of a page is. A line's end always ends one. */
export function piecesOf({ text, breaks }: Pick<PageText, 'text' | 'breaks'>, lang?: string): [number, number][] {
	const edges = [...new Set([0, ...breaks, text.length])];
	return edges.slice(1).flatMap((to, i) => pieces(text.slice(edges[i], to), lang).map(([a, b]): [number, number] => [a + edges[i], b + edges[i]]));
}

// Spaces and hyphens depend on where the lines end, so they don't count.
const LOOSE = /[\s\u00ad\u2010-]/;
const same = (c: string) => (/[\ufb00-\ufb06]/.test(c) ? c.normalize('NFKC') : c);
const bare = (s: string) => Array.from(s, (c) => (LOOSE.test(c) ? '' : same(c))).join('');

/** Whether both are the same words, however their lines are broken. */
export const sameWords = (a: string, b: string) => bare(a) === bare(b);

/** Where `needle` stands in a page's text, else null. */
export function findWords(text: string, needle: string): [number, number] | null {
	const want = bare(needle);
	if (!want) return null;
	let flat = '';
	const from: number[] = [];
	for (let i = 0; i < text.length; i++) {
		if (LOOSE.test(text[i])) continue;
		for (const c of same(text[i])) {
			flat += c;
			from.push(i);
		}
	}
	const at = flat.indexOf(want);
	return at < 0 ? null : [from[at], from[at + want.length - 1] + 1];
}

/** Whether two boxes stand side by side along a line, so that one box can cover both. */
function joins(a: Box, b: Box, from: 'left' | 'top', to: 'right' | 'bottom', side: 'top' | 'left', far: 'bottom' | 'right') {
	const deep = Math.min(a[far] - a[side], b[far] - b[side]);
	const shared = Math.min(a[far], b[far]) - Math.max(a[side], b[side]);
	const gap = Math.max(a[from], b[from]) - Math.min(a[to], b[to]);
	return shared > deep * 0.6 && gap < deep;
}

/** Boxes of one line made one. Lines may run down the window, on a turned page. */
export function joinBoxes(boxes: Box[]): Box[] {
	const out: Box[] = [];
	for (const b of boxes) {
		const a = out.at(-1);
		const across = a && a.right - a.left + b.right - b.left >= a.bottom - a.top + b.bottom - b.top;
		if (a && (across ? joins(a, b, 'left', 'right', 'top', 'bottom') : joins(a, b, 'top', 'bottom', 'left', 'right')))
			out[out.length - 1] = {
				left: Math.min(a.left, b.left),
				top: Math.min(a.top, b.top),
				right: Math.max(a.right, b.right),
				bottom: Math.max(a.bottom, b.bottom)
			};
		else out.push({ left: b.left, top: b.top, right: b.right, bottom: b.bottom });
	}
	return out;
}

/** The boxes around a page's words from `start` to `end`, in the frame's coordinates. */
export function boxesOf(page: PageText, start: number, end: number): Box[] {
	const boxes: Box[] = [];
	page.nodes.forEach((n, i) => {
		const a = Math.max(start - page.starts[i], 0);
		const b = Math.min(end - page.starts[i], n.length);
		if (a >= b || !n.data.slice(a, b).trim()) return;
		const range = n.ownerDocument.createRange();
		range.setStart(n, a);
		range.setEnd(n, b);
		for (const r of range.getClientRects()) if (r.width > 0 && r.height > 0) boxes.push(r);
	});
	return joinBoxes(boxes);
}
