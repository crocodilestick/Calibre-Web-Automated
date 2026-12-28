// Selecting words by touch without the browser's own selection. That one brings the
// phone's Copy bar and, in Chrome on Android, a search panel, and both cover the page.
// Here the book's text can't be selected natively; a long press is found by where the
// words are drawn. Everything works in whole words.

/** A word, or the punctuation between two, in a block of the page. */
interface Piece {
	range: Range;
}

const BLOCKY = /^(block|flex|grid|list-item|table|table-cell|table-row|flow-root)/;
// Around the finger: between lines, or just past either end of one.
const NEARBY = [[0, 0], [0, -12], [0, 12], [-24, 0], [24, 0], [-48, 0], [48, 0]];

function blockOf(el: Element): Element | null {
	const view = el.ownerDocument.defaultView;
	for (let e: Element | null = el; e && e.localName !== 'body' && e.localName !== 'html'; e = e.parentElement)
		if (BLOCKY.test(view?.getComputedStyle(e).display ?? '')) return e;
	return null;
}

function textNodes(root: Node): Text[] {
	const doc = root.ownerDocument!;
	const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
	const nodes: Text[] = [];
	for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n as Text);
	return nodes;
}

/** Where each word and mark of a text starts and ends, spaces left out. */
export function pieces(text: string, lang?: string): [number, number][] {
	if (typeof Intl !== 'undefined' && 'Segmenter' in Intl) {
		let words: Intl.Segmenter;
		try {
			words = new Intl.Segmenter(lang || undefined, { granularity: 'word' });
		} catch {
			words = new Intl.Segmenter(undefined, { granularity: 'word' }); // a book's bad lang
		}
		return Array.from(words.segment(text), (s): [number, number] => [s.index, s.index + s.segment.length]).filter(([a, b]) => text.slice(a, b).trim());
	}
	return Array.from(text.matchAll(/\S+/g), (m): [number, number] => [m.index, m.index + m[0].length]);
}

function piecesIn(block: Element): Piece[] {
	const doc = block.ownerDocument;
	// One text for the block, so a word split by markup (a drop cap) stays one word.
	const nodes = textNodes(block);
	const starts: number[] = [];
	let text = '';
	for (const n of nodes) {
		starts.push(text.length);
		text += n.data;
	}
	let at = 0;
	const point = (offset: number, end: boolean): [Text, number] => {
		while (at + 1 < nodes.length && (end ? starts[at + 1] < offset : starts[at + 1] <= offset)) at++;
		return [nodes[at], offset - starts[at]];
	};
	return pieces(text, doc.documentElement.lang).map(([a, b]) => {
		const range = doc.createRange();
		range.setStart(...point(a, false));
		range.setEnd(...point(b, true));
		return { range };
	});
}

const known = new WeakMap<Element, Piece[]>();

/** The word at, or nearest to, a point of the page (in its own coordinates). */
export function wordAt(doc: Document, x: number, y: number): Range | null {
	let block: Element | null = null;
	for (const [dx, dy] of NEARBY) {
		const el = doc.elementFromPoint(x + dx, y + dy);
		block = el && blockOf(el);
		if (block) break;
	}
	if (!block) return null;
	let list = known.get(block);
	if (!list) known.set(block, (list = piecesIn(block)));
	let best: Range | null = null;
	let least = Infinity;
	for (const { range } of list) {
		for (const r of range.getClientRects()) {
			const dx = Math.max(r.left - x, 0, x - r.right);
			const dy = Math.max(r.top - y, 0, y - r.bottom);
			// The line counts for more than the distance along it.
			const far = dx + dy * 8;
			if (far < least) {
				least = far;
				best = range;
				if (!far) return range;
			}
		}
	}
	return best;
}

/** From the start of the earlier range to the end of the later one. */
export function spanOf(a: Range, b: Range): Range {
	const out = a.cloneRange();
	if (b.compareBoundaryPoints(Range.START_TO_START, a) < 0) out.setStart(b.startContainer, b.startOffset);
	if (b.compareBoundaryPoints(Range.END_TO_END, a) > 0) out.setEnd(b.endContainer, b.endOffset);
	return out;
}

/** A range's words as they read: one space for any run, a new line for each paragraph. */
export function textOf(range: Range): string {
	const doc = range.startContainer.ownerDocument!;
	const root = range.commonAncestorContainer;
	const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
	let out = '';
	let last: Element | null = null;
	for (let n: Node | null = root; n; n = walker.nextNode()) {
		if (!range.intersectsNode(n)) continue;
		if ((n as Element).localName === 'br') out += '\n';
		if (n.nodeType !== Node.TEXT_NODE) continue;
		const node = n as Text;
		const words = node.data.slice(node === range.startContainer ? range.startOffset : 0, node === range.endContainer ? range.endOffset : undefined);
		if (!words.trim() && !out) continue;
		const block = node.parentElement && blockOf(node.parentElement);
		if (words.trim()) {
			if (last && block !== last) out += '\n';
			last = block;
		}
		out += words.replace(/\u00ad/g, '').replace(/\s+/g, ' ');
	}
	return out.replace(/ *\n\s*/g, '\n').replace(/ {2,}/g, ' ').trim();
}
