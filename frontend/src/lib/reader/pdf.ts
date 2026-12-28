// PDF.js runs in a frame (cps/templates/readpdf.html) with its toolbar hidden. This is the
// app's hold on it: PdfReader.svelte draws the bars and calls in here. The frame is same
// origin, so its PDFViewerApplication is used directly. Written for the vendored
// PDF.js 4.5.136; the two places that lean on its internals say so.
import { inkOf, type Selected } from './highlights';
import type { Mark } from './marks';
import { boxesOf, findWords, flowing, partOf, piecesOf, rangeOf, readLayer, readPlace, sameWords, wordsIn, writePlace, type Box, type PageText } from './pdf-text';
import { THEMES, type ReaderTheme } from './settings';

/** 'original' shows the file's own colours. */
export type PdfPage = 'original' | ReaderTheme;
export type PdfFit = 'auto' | 'page-width' | 'page-fit';

export interface PdfSettings {
	page: PdfPage;
	fit: PdfFit;
	flow: 'scrolled' | 'paginated';
	/** Two pages side by side. */
	spread: boolean;
	/** With two pages: the first stands alone, as in a printed book. */
	cover: boolean;
}

const KEY = 'cwa.reader.pdf';
const DEFAULTS: PdfSettings = { page: 'original', fit: 'auto', flow: 'scrolled', spread: false, cover: true };

/** Saved settings over the defaults; anything unknown falls back. */
export function sanitizePdf(raw: unknown): PdfSettings {
	const r = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
	return {
		page: typeof r.page === 'string' && Object.hasOwn(THEMES, r.page) ? (r.page as ReaderTheme) : DEFAULTS.page,
		fit: r.fit === 'page-width' || r.fit === 'page-fit' ? r.fit : DEFAULTS.fit,
		flow: r.flow === 'paginated' ? 'paginated' : DEFAULTS.flow,
		spread: r.spread === true,
		cover: r.cover !== false
	};
}

export function loadPdfSettings(): PdfSettings {
	try {
		return sanitizePdf(JSON.parse(localStorage.getItem(KEY) ?? 'null'));
	} catch {
		return { ...DEFAULTS };
	}
}

export function savePdfSettings(s: PdfSettings) {
	try {
		localStorage.setItem(KEY, JSON.stringify(s));
	} catch {
		// Private mode: the settings last for this page only.
	}
}

/** The last page on screen with `page`: two pages lie side by side as a spread, and the one
 *  PDF.js counts from is its first, so a book would end one page early. */
export function lastBeside(page: number, pages: number, s: Pick<PdfSettings, 'spread' | 'cover'>): number {
	const first = s.spread && (s.cover ? page > 1 && page % 2 === 0 : page % 2 === 1);
	return Math.min(first ? page + 1 : page, pages);
}

export interface PdfOutlineItem {
	title: string;
	dest: string | unknown[] | null;
	url?: string | null;
	items: PdfOutlineItem[];
}

export interface PdfHit {
	/** Its place among all matches. */
	n: number;
	/** 0-based page, and which match on that page. */
	page: number;
	index: number;
	pre: string;
	match: string;
	post: string;
}

export interface PdfSearchState {
	groups: { page: number; hits: PdfHit[] }[];
	count: number;
	/** 0 to 1. */
	progress: number;
	done: boolean;
}

export interface PdfHooks {
	/** The document is open and stands at its first page. */
	onready(pages: number): void;
	onpage(page: number): void;
	onscale(scale: number): void;
	onsearch(state: PdfSearchState): void;
	/** The viewer asks for the file's password itself. */
	onpassword(): void;
	onerror(message: string): void;
	/** Keys pressed in the page, before PDF.js sees them. True: handled. */
	onkey(e: KeyboardEvent): boolean;
	/** A tap or click on the page away from links and selected text; 0 to 1 from the left. */
	ontap(at: number, touch: boolean): void;
	/** A highlight was tapped; it ends `y` pixels down the frame. False: treat it as any tap. */
	onmark(mark: Mark, y: number): boolean;
	/** Words were selected and the pointer let go; null once nothing is selected. The box is
	 * in the frame's coordinates. */
	onselect(selected: Selected | null): void;
	/** The page moved under whatever lies over it. */
	onmoved(): void;
}

interface TextItem {
	str?: string;
	hasEOL?: boolean;
}
interface PdfPageProxy {
	getTextContent(o: object): Promise<{ items: TextItem[] }>;
	getViewport(o: { scale: number }): { width: number; height: number };
	render(o: object): { promise: Promise<void> };
}
interface PdfDocument {
	numPages: number;
	annotationStorage: { size: number };
	getOutline(): Promise<PdfOutlineItem[] | null>;
	getDestination(name: string): Promise<unknown[] | null>;
	getPageIndex(ref: unknown): Promise<number>;
	getPage(n: number): Promise<PdfPageProxy>;
}
interface FindController {
	pageMatches: (number[] | undefined)[];
	pageMatchesLength: number[][];
	scrollMatchIntoView(o: object): void;
	_linkService: unknown;
	_selected: { pageIdx: number; matchIdx: number };
	_scrollMatches: boolean;
}
interface ViewerApp {
	initializedPromise: Promise<void>;
	eventBus: { on(name: string, run: (e: Record<string, unknown>) => void): void; dispatch(name: string, data: object): void };
	pdfDocument: PdfDocument | null;
	pdfViewer: { currentScale: number; currentScaleValue: string; scrollMode: number; spreadMode: number; nextPage(): boolean; previousPage(): boolean };
	pdfLinkService: { goToDestination(dest: unknown): Promise<void> };
	findController: FindController;
	passwordPrompt: { open(): Promise<void> };
	isInitialViewSet: boolean;
	page: number;
	pagesCount: number;
	zoomIn(): void;
	zoomOut(): void;
	rotatePages(delta: number): void;
}

const SCROLL = { scrolled: 0, paginated: 3 } as const;
const AROUND = 48;

/** The words around a match. `raw` is a page's text without its line ends, whose places are
 * in `breaks`: PDF.js counts matches in that form. */
export function excerpt(raw: string, breaks: number[], at: number, length: number): { pre: string; match: string; post: string } {
	const from = Math.max(0, at - AROUND);
	const to = Math.min(raw.length, at + length + AROUND);
	const cut = (a: number, b: number) => {
		let out = '';
		let last = a;
		for (const x of breaks) {
			if (x <= a || x > b) continue;
			out += raw.slice(last, x) + ' ';
			last = x;
		}
		return (out + raw.slice(last, b)).replace(/\s+/g, ' ');
	};
	let pre = cut(from, at);
	let post = cut(at + length, to);
	// Whole words at both ends.
	if (from > 0) pre = '…' + pre.replace(/^\S*\s/, '');
	if (to < raw.length) post = post.replace(/\s\S*$/, '') + '…';
	return { pre, match: cut(at, at + length), post };
}

const channels = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);

/** Values for an SVG filter that draws black as the page's ink and white as its ground. */
export function pageTint(theme: ReaderTheme): string[] {
	const { bg, fg } = THEMES[theme];
	const ground = channels(bg);
	return channels(fg).map((ink, i) => `${ink.toFixed(3)} ${ground[i].toFixed(3)}`);
}

export class PdfView {
	#win: Window;
	#app: ViewerApp;
	#hooks: PdfHooks;
	#ready = false;
	#loaded = false;
	#texts = new Map<number, Promise<{ raw: string; breaks: number[] }>>();
	#run = 0;
	#jumping = false;
	/** This search's matches by page, so that each is cut out of its text once. */
	#found = new Map<number, PdfHit[]>();
	#searchTimer: ReturnType<typeof setTimeout> | undefined;

	/** Takes hold of the viewer in a loaded frame; null when the frame holds something else. */
	static attach(frame: HTMLIFrameElement, hooks: PdfHooks): PdfView | null {
		const win = frame.contentWindow as (Window & { PDFViewerApplication?: ViewerApp }) | null;
		return win?.PDFViewerApplication ? new PdfView(win, win.PDFViewerApplication, hooks) : null;
	}

	private constructor(win: Window, app: ViewerApp, hooks: PdfHooks) {
		this.#win = win;
		this.#app = app;
		this.#hooks = hooks;
		app.initializedPromise.then(() => this.#hook()).catch((e) => hooks.onerror(String(e)));
	}

	#hook() {
		const { eventBus, passwordPrompt } = this.#app;
		eventBus.on('pagesloaded', () => {
			this.#loaded = true;
			this.#open();
		});
		eventBus.on('documentinit', () => this.#open());
		eventBus.on('documenterror', (e) => this.#hooks.onerror(String(e.message ?? '')));
		eventBus.on('pagechanging', () => this.#ready && this.#hooks.onpage(this.#app.page));
		eventBus.on('scalechanging', () => this.#hooks.onscale(this.#app.pdfViewer.currentScale));
		eventBus.on('textlayerrendered', (e) => {
			this.#drawMarks(Number(e.pageNumber));
			this.#hooks.onmoved();
		});
		eventBus.on('updatefindmatchescount', () => this.#searched());
		eventBus.on('updatefindcontrolstate', () => this.#searched());
		const ask = passwordPrompt.open.bind(passwordPrompt);
		passwordPrompt.open = () => {
			this.#hooks.onpassword();
			return ask();
		};
		this.#holdSearch();
		this.#win.addEventListener(
			'keydown',
			(e) => {
				if (!this.#hooks.onkey(e)) return;
				e.preventDefault();
				e.stopImmediatePropagation();
			},
			{ capture: true }
		);
		// A click that takes a selection away does nothing else.
		let dismissing = false;
		this.#win.addEventListener('pointerdown', () => (dismissing = this.#selecting), { capture: true });
		this.#win.addEventListener('click', (e) => {
			const on = e.target as Element | null;
			if (e.defaultPrevented || e.button || !on?.closest?.('#viewerContainer') || on.closest('a, button, input, select, textarea, [contenteditable]')) return;
			if (dismissing || !this.#win.getSelection()?.isCollapsed) return;
			const hit = this.#markAt(e.clientX, e.clientY);
			if (hit && this.#hooks.onmark(hit.mark, hit.bottom)) return;
			this.#hooks.ontap(e.clientX / this.#win.innerWidth, (e as PointerEvent).pointerType !== 'mouse');
		});
	}

	#open() {
		if (this.#ready || !this.#loaded || !this.#app.isInitialViewSet) return;
		this.#ready = true;
		this.#hooks.onready(this.#app.pagesCount);
	}

	// ---- moving ----------------------------------------------------------------
	get page() {
		return this.#app.page;
	}

	goTo(page: number) {
		this.#app.page = Math.min(Math.max(Math.round(page), 1), this.#app.pagesCount);
	}

	next() {
		this.#app.pdfViewer.nextPage();
	}

	prev() {
		this.#app.pdfViewer.previousPage();
	}

	focus() {
		this.#win.document.getElementById('viewerContainer')?.focus({ preventScroll: true });
	}

	// ---- looks -----------------------------------------------------------------
	apply(s: PdfSettings) {
		const viewer = this.#app.pdfViewer;
		const scroll = SCROLL[s.flow];
		const spread = s.spread ? (s.cover ? 2 : 1) : 0;
		if (viewer.scrollMode !== scroll) viewer.scrollMode = scroll;
		if (viewer.spreadMode !== spread) viewer.spreadMode = spread;
	}

	fit(value: PdfFit) {
		this.#app.pdfViewer.currentScaleValue = value;
	}

	zoom(by: 1 | -1) {
		if (by > 0) this.#app.zoomIn();
		else this.#app.zoomOut();
	}

	rotate() {
		this.#app.rotatePages(90);
	}

	/** Colours the pages and what surrounds them. A dark page turns the hues around first,
	 * so that pictures and coloured text keep theirs once light and dark have swapped. */
	paint(page: PdfPage, around: ReaderTheme) {
		const doc = this.#win.document;
		doc.documentElement.style.setProperty('--body-bg-color', THEMES[around].bg);
		doc.documentElement.style.colorScheme = THEMES[around].dark ? 'dark' : 'light';
		let style = doc.getElementById('cwa-page-style');
		if (!style) {
			style = doc.createElement('style');
			style.id = 'cwa-page-style';
			doc.head.append(style);
		}
		doc.getElementById('cwa-page-filter')?.remove();
		// Search matches, readable on every ground.
		const found = `.textLayer .highlight { --highlight-bg-color: rgb(54 160 140 / 0.4); --highlight-selected-bg-color: rgb(224 160 40 / 0.6); --highlight-backdrop-filter: none; --highlight-selected-backdrop-filter: none; }`;
		const dark = page !== 'original' && THEMES[page].dark;
		// Highlights tint the page and leave the letters their colour, as in FoliateView.
		const made = `
			.cwa-marks { position: absolute; inset: 0; overflow: hidden; pointer-events: none; mix-blend-mode: ${dark ? 'screen' : 'multiply'}; }
			.cwa-marks > div { position: absolute; inset: 0; opacity: ${dark ? 0.4 : 0.45}; }
			.cwa-marks > div > div { position: absolute; background: currentColor; }
			.cwa-marks > :not(.highlight) { opacity: 0.9; }
			.cwa-marks > :not(.highlight) > div { background: none; border-bottom: 2px solid; }
			.cwa-marks > .strikethrough > div { border: 0; background: linear-gradient(currentColor 0 0) center / 100% 2px no-repeat; }
			.cwa-touch .textLayer, .cwa-touch .textLayer * { -webkit-user-select: none !important; user-select: none !important; -webkit-touch-callout: none !important; }`;
		style.textContent = found + made;
		if (page === 'original') return;
		const NS = 'http://www.w3.org/2000/svg';
		const svg = doc.createElementNS(NS, 'svg');
		svg.id = 'cwa-page-filter';
		svg.setAttribute('width', '0');
		svg.setAttribute('height', '0');
		svg.setAttribute('aria-hidden', 'true');
		svg.style.position = 'absolute';
		const filter = doc.createElementNS(NS, 'filter');
		filter.id = 'cwa-page';
		filter.setAttribute('color-interpolation-filters', 'sRGB');
		const map = doc.createElementNS(NS, 'feComponentTransfer');
		pageTint(page).forEach((values, i) => {
			const f = doc.createElementNS(NS, ['feFuncR', 'feFuncG', 'feFuncB'][i]);
			f.setAttribute('type', 'table');
			f.setAttribute('tableValues', values);
			map.append(f);
		});
		filter.append(map);
		svg.append(filter);
		doc.body.append(svg);
		const { bg } = THEMES[page];
		style.textContent = `${found}${made}
			.pdfViewer .page { background-color: ${bg}; }
			.pdfViewer .canvasWrapper canvas { filter: ${dark ? 'hue-rotate(180deg) ' : ''}url(#cwa-page); }`;
	}

	// ---- contents and thumbnails -----------------------------------------------
	async outline(): Promise<PdfOutlineItem[]> {
		return (await this.#app.pdfDocument?.getOutline()) ?? [];
	}

	/** The page a contents entry leads to, or null. */
	async pageOf(dest: PdfOutlineItem['dest']): Promise<number | null> {
		const doc = this.#app.pdfDocument;
		if (!doc || !dest) return null;
		try {
			const to = typeof dest === 'string' ? await doc.getDestination(dest) : dest;
			const ref = to?.[0];
			if (typeof ref === 'number') return ref + 1;
			return ref ? (await doc.getPageIndex(ref)) + 1 : null;
		} catch {
			return null;
		}
	}

	follow(item: PdfOutlineItem) {
		if (item.url) window.open(item.url, '_blank', 'noopener');
		else if (item.dest) this.#app.pdfLinkService.goToDestination(item.dest);
	}

	/** A small picture of a page, as a blob: URL the caller lets go of. */
	async thumbnail(page: number, width: number): Promise<string | null> {
		const doc = this.#app.pdfDocument;
		if (!doc) return null;
		const p = await doc.getPage(page);
		const viewport = p.getViewport({ scale: width / p.getViewport({ scale: 1 }).width });
		// In the frame's document: that is where PDF.js puts the file's fonts.
		const canvas = this.#win.document.createElement('canvas');
		canvas.width = Math.round(viewport.width);
		canvas.height = Math.round(viewport.height);
		await p.render({ canvasContext: canvas.getContext('2d', { alpha: false }), viewport }).promise;
		const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.8));
		canvas.width = canvas.height = 0;
		return blob && URL.createObjectURL(blob);
	}

	// ---- words -----------------------------------------------------------------
	#selecting = false;
	#settleTimer: ReturnType<typeof setTimeout> | undefined;
	#marks: Mark[] = [];
	/** The page each highlight without a place was found on. */
	#foundOn = new Map<Mark, number>();
	#drawnMarks = new WeakMap<Element, Mark>();

	get document() {
		return this.#win.document;
	}

	/** The text layers on the pages PDF.js has drawn, with their page numbers. */
	#layers(): { layer: Element; page: number }[] {
		return [...this.document.querySelectorAll('.page > .textLayer:not([hidden])')].map((layer) => ({
			layer,
			page: Number((layer.parentElement as HTMLElement).dataset.pageNumber)
		}));
	}

	/** Has the reader follow selections: the browser's own with a mouse. With `touch` the
	 * pages' words can't be selected natively, and the caller does it. */
	watchWords(touch: boolean) {
		const doc = this.document;
		if (touch) doc.documentElement.classList.add('cwa-touch');
		let down = false;
		const report = () => {
			const sel = doc.getSelection();
			const picked = sel?.type === 'Range' ? this.describe(sel.getRangeAt(0)) : null;
			if (picked) this.#selecting = true;
			else if (this.#selecting) this.#selecting = false;
			else return;
			this.#hooks.onselect(picked);
		};
		const settle = (wait: number) => {
			clearTimeout(this.#settleTimer);
			this.#settleTimer = setTimeout(() => !down && report(), wait);
		};
		const up = () => {
			if (!down) return;
			down = false;
			settle(0);
		};
		doc.addEventListener('pointerdown', (e) => (down = e.pointerType === 'mouse'));
		doc.addEventListener('pointerup', up);
		// The button may be let go outside the frame.
		doc.documentElement.addEventListener('mouseenter', (e) => e.buttons === 0 && up());
		doc.addEventListener('selectionchange', () => settle(doc.getSelection()?.type === 'Range' ? 250 : 0));
		doc.getElementById('viewerContainer')?.addEventListener(
			'scroll',
			() => {
				this.#hooks.onmoved();
				if (this.#selecting) settle(100);
			},
			{ passive: true }
		);
		this.#win.addEventListener('resize', () => this.#hooks.onmoved());
	}

	clearSelection() {
		clearTimeout(this.#settleTimer);
		this.document.getSelection()?.removeAllRanges();
		if (!this.#selecting) return;
		this.#selecting = false;
		this.#hooks.onselect(null);
	}

	/** A range as a highlight's place, words and box; null when it holds no words. */
	describe(range: Range): Selected | null {
		const parts: { page: number; start: number; end: number; words: string }[] = [];
		const boxes: Box[] = [];
		for (const { layer, page } of this.#layers()) {
			if (!range.intersectsNode(layer)) continue;
			const text = readLayer(layer);
			const part = partOf(text, range);
			if (!part) continue;
			parts.push({ page, start: part[0], end: part[1], words: wordsIn(text, ...part) });
			boxes.push(...boxesOf(text, ...part));
		}
		if (!parts.length || !boxes.length) return null;
		const a = parts[0];
		const z = parts[parts.length - 1];
		return {
			cfi: writePlace({ first: a.page, start: a.start, last: z.page, end: z.end }),
			text: flowing(parts.map((p) => p.words).join('\n')),
			box: {
				left: Math.min(...boxes.map((b) => b.left)),
				right: Math.max(...boxes.map((b) => b.right)),
				top: Math.min(...boxes.map((b) => b.top)),
				bottom: Math.max(...boxes.map((b) => b.bottom))
			}
		};
	}

	/** The word at, or nearest to, a point of the frame. */
	wordAt(x: number, y: number): Range | null {
		let best: { layer: Element; far: number } | null = null;
		for (const { layer } of this.#layers()) {
			const r = layer.getBoundingClientRect();
			const far = Math.max(r.left - x, 0, x - r.right) + Math.max(r.top - y, 0, y - r.bottom);
			if (!best || far < best.far) best = { layer, far };
		}
		if (!best || best.far > 60) return null;
		const text = readLayer(best.layer);
		let word: [number, number] | null = null;
		let least = Infinity;
		for (const piece of piecesOf(text)) {
			for (const r of boxesOf(text, ...piece)) {
				const dx = Math.max(r.left - x, 0, x - r.right);
				const dy = Math.max(r.top - y, 0, y - r.bottom);
				// The line counts for more than the distance along it.
				const far = dx + dy * 8;
				if (far < least) [least, word] = [far, piece];
			}
			if (!least) break;
		}
		return word && rangeOf(text, ...word);
	}

	/** Boxes around a range's words, for drawing a selection. */
	boxesOf(range: Range): DOMRect[] {
		const boxes = this.#layers().flatMap(({ layer }) => {
			if (!range.intersectsNode(layer)) return [];
			const text = readLayer(layer);
			const part = partOf(text, range);
			return part ? boxesOf(text, ...part) : [];
		});
		return boxes.map((b) => new DOMRect(b.left, b.top, b.right - b.left, b.bottom - b.top));
	}

	/** Draws the reader's highlights, now and on each page as PDF.js gets to it. */
	mark(marks: Mark[]) {
		this.#marks = marks;
		this.#foundOn.clear();
		for (const { page } of this.#layers()) this.#drawMarks(page);
	}

	/** Which of a page's words a highlight covers. */
	#partFor(mark: Mark, page: number, text: PageText): [number, number] | null {
		const at = readPlace(mark.cfi);
		if (at) {
			if (page < at.first || page > at.last) return null;
			const start = page === at.first ? at.start : 0;
			const end = page === at.last ? at.end : text.text.length;
			if (at.first !== at.last || sameWords(text.text.slice(start, end), mark.text)) return [start, end];
			// Another edition of the file, perhaps: the words may still be on the page.
			return findWords(text.text, mark.text);
		}
		// Made in another file or app. A few words would turn up all over the book.
		if (mark.text.length < 20 || (this.#foundOn.get(mark) ?? page) !== page) return null;
		const part = findWords(text.text, mark.text);
		if (part) this.#foundOn.set(mark, page);
		return part;
	}

	#drawMarks(page: number) {
		const el = this.document.querySelector(`.page[data-page-number="${page}"]`);
		const layer = el?.querySelector(':scope > .textLayer');
		if (!el || !layer) return;
		el.querySelector(':scope > .cwa-marks')?.remove();
		if (!this.#marks.length) return;
		const text = readLayer(layer);
		const paper = el.getBoundingClientRect();
		// Inside the page's border.
		const left = paper.left + el.clientLeft;
		const top = paper.top + el.clientTop;
		const all = this.document.createElement('div');
		all.className = 'cwa-marks';
		for (const mark of this.#marks) {
			const part = this.#partFor(mark, page, text);
			if (!part) continue;
			const one = this.document.createElement('div');
			one.className = ['underline', 'strikethrough', 'squiggly'].find((s) => s === mark.style) ?? 'highlight';
			one.style.color = inkOf(mark.color);
			for (const b of boxesOf(text, ...part)) {
				const box = this.document.createElement('div');
				// Shares of the page, which hold while it grows or shrinks.
				box.style.left = `${((b.left - left) / el.clientWidth) * 100}%`;
				box.style.top = `${((b.top - top) / el.clientHeight) * 100}%`;
				box.style.width = `${((b.right - b.left) / el.clientWidth) * 100}%`;
				box.style.height = `${((b.bottom - b.top) / el.clientHeight) * 100}%`;
				one.append(box);
			}
			if (!one.childElementCount) continue;
			this.#drawnMarks.set(one, mark);
			all.append(one);
		}
		if (all.childElementCount) el.insertBefore(all, layer);
	}

	/** The highlight at a point of the frame; the one on top where two overlap. */
	#markAt(x: number, y: number): { mark: Mark; bottom: number } | null {
		for (const one of [...this.document.querySelectorAll('.cwa-marks > div')].reverse()) {
			const boxes = [...one.children].map((c) => c.getBoundingClientRect());
			if (!boxes.some((b) => x >= b.left && x <= b.right && y >= b.top && y <= b.bottom)) continue;
			const mark = this.#drawnMarks.get(one);
			if (mark) return { mark, bottom: Math.max(...boxes.map((b) => b.bottom)) };
		}
		return null;
	}

	// ---- search ----------------------------------------------------------------
	/** PDF.js goes to the first match as soon as it has one, which would move the reader's
	 * place while they type. Internals: _linkService is only used for that here. */
	#holdSearch() {
		const find = this.#app.findController;
		const app = this.#app;
		find._linkService = {
			get page() {
				return app.page;
			},
			set page(_) {},
			get pagesCount() {
				return app.pagesCount;
			}
		};
		const scroll = find.scrollMatchIntoView.bind(find);
		find.scrollMatchIntoView = (o) => {
			if (this.#jumping) scroll(o);
		};
	}

	search(query: string, o: { matchCase: boolean; wholeWords: boolean }) {
		this.#run++;
		this.#jumping = false;
		this.#found.clear();
		// Until PDF.js starts (it waits a moment) it still holds the last search's matches.
		this.#app.findController.pageMatches.length = 0;
		this.#app.eventBus.dispatch('find', {
			source: this,
			type: '',
			query,
			caseSensitive: o.matchCase,
			entireWord: o.wholeWords,
			highlightAll: true,
			findPrevious: false,
			matchDiacritics: false
		});
	}

	clearSearch() {
		this.#run++;
		clearTimeout(this.#searchTimer);
		this.#searchTimer = undefined;
		this.#app.eventBus.dispatch('findbarclose', { source: this });
	}

	/** Internals: the controller has no call for "go to this match", so its selection is set. */
	showHit(hit: PdfHit) {
		const find = this.#app.findController;
		const before = find._selected.pageIdx;
		find._selected.pageIdx = hit.page;
		find._selected.matchIdx = hit.index;
		find._scrollMatches = true;
		this.#jumping = true;
		if (this.#app.page !== hit.page + 1) this.goTo(hit.page + 1);
		for (const pageIndex of new Set([before, hit.page]))
			if (pageIndex >= 0) this.#app.eventBus.dispatch('updatetextlayermatches', { source: find, pageIndex });
	}

	#text(page: number) {
		let text = this.#texts.get(page);
		if (!text) {
			text = (async () => {
				const p = await this.#app.pdfDocument!.getPage(page + 1);
				const { items } = await p.getTextContent({ disableNormalization: true });
				let raw = '';
				const breaks: number[] = [];
				for (const item of items) {
					raw += item.str ?? '';
					if (item.hasEOL) breaks.push(raw.length);
				}
				return { raw, breaks };
			})();
			this.#texts.set(page, text);
		}
		return text;
	}

	#searched() {
		// PDF.js reports after every page; the list follows a few times a second.
		this.#searchTimer ??= setTimeout(() => {
			this.#searchTimer = undefined;
			this.#report();
		}, 200);
	}

	async #report() {
		const run = this.#run;
		const { pageMatches, pageMatchesLength } = this.#app.findController;
		const total = this.#app.pagesCount;
		let seen = 0;
		let count = 0;
		const groups: PdfSearchState['groups'] = [];
		for (let page = 0; page < total; page++) {
			const at = pageMatches[page];
			if (!at) continue;
			seen++;
			if (!at.length) continue;
			let hits = this.#found.get(page);
			if (!hits) {
				const lengths = pageMatchesLength[page];
				const { raw, breaks } = await this.#text(page);
				if (run !== this.#run) return;
				hits = at.map((x, index) => ({ n: 0, page, index, ...excerpt(raw, breaks, x, lengths[index]) }));
				this.#found.set(page, hits);
			}
			// Pages are not read in order for certain, so the numbers are set last.
			hits.forEach((h, i) => (h.n = count + i));
			groups.push({ page, hits });
			count += hits.length;
		}
		const done = seen === total;
		this.#hooks.onsearch({ groups, count, progress: total ? seen / total : 1, done });
		if (run !== this.#run) return;
		// Pages without a match are not reported, so look again until all are read.
		if (!done) this.#searched();
	}

	// ---- out -------------------------------------------------------------------
	/** Whether a form in the file was filled in; only PDF.js can save that. */
	get changed() {
		return (this.#app.pdfDocument?.annotationStorage.size ?? 0) > 0;
	}

	save() {
		this.#app.eventBus.dispatch('download', { source: this });
	}

	print() {
		this.#app.eventBus.dispatch('print', { source: this });
	}

	destroy() {
		this.#run++;
		clearTimeout(this.#settleTimer);
		clearTimeout(this.#searchTimer);
	}
}
