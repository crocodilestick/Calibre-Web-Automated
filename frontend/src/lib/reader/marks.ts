// KOReader highlights inside the web reader. KOReader sends each highlight's text,
// not a position CWA's reader understands, so the text is found again in each
// section as it loads. Whitespace is compared loosely; a long highlight that
// doesn't match whole is matched by its first and last words.

/** A highlight to mark in the book. */
export interface Mark {
	text: string;
	note: string | null;
	/** Exact position when the app sent one; otherwise the text is searched for. */
	cfi?: string | null;
	/** Where it came from, e.g. "KOReader" or "Readest". */
	source?: string;
	/** Absent for highlights that can't be changed here. */
	id?: number;
	color?: string | null;
	style?: string | null;
	editable?: boolean;
}

export interface TextPoint {
	/** Index into the list of text nodes. */
	node: number;
	offset: number;
}

const EDGE = 60;

function squash(s: string): string {
	return s.replace(/\s+/g, ' ').trim();
}

/** Where `needle` runs across `texts` (a section's text nodes in order), else null. */
export function locate(texts: string[], needle: string): { start: TextPoint; end: TextPoint } | null {
	const want = squash(needle);
	if (!want) return null;
	// The section's text with whitespace runs squashed, and where each character came from.
	let flat = '';
	const from: TextPoint[] = [];
	let space = true;
	texts.forEach((t, node) => {
		for (let offset = 0; offset < t.length; offset++) {
			if (/\s/.test(t[offset])) {
				if (space) continue;
				space = true;
				flat += ' ';
			} else {
				space = false;
				flat += t[offset];
			}
			from.push({ node, offset });
		}
	});
	const span = (at: number, length: number) => {
		const last = from[at + length - 1];
		return { start: from[at], end: { node: last.node, offset: last.offset + 1 } };
	};
	const whole = flat.indexOf(want);
	if (whole >= 0) return span(whole, want.length);
	if (want.length < EDGE * 2) return null;
	// Long passages: KOReader may tidy the text in the middle (hyphens, footnote marks).
	const head = want.slice(0, EDGE);
	const tail = want.slice(-EDGE);
	const a = flat.indexOf(head);
	if (a < 0) return null;
	// The last match of the tail within reach, so the mark covers the whole passage.
	const b = flat.lastIndexOf(tail, a + want.length * 2);
	if (b < a + head.length) return null;
	return span(a, b + tail.length - a);
}

/** A DOM Range for `needle` in `doc`, else null. */
export function findRange(doc: Document, needle: string): Range | null {
	const nodes: Text[] = [];
	const walker = doc.createTreeWalker(doc.body ?? doc.documentElement, NodeFilter.SHOW_TEXT);
	for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n as Text);
	const found = locate(
		nodes.map((n) => n.data),
		needle
	);
	if (!found) return null;
	const range = doc.createRange();
	range.setStart(nodes[found.start.node], found.start.offset);
	range.setEnd(nodes[found.end.node], found.end.offset);
	return range;
}
