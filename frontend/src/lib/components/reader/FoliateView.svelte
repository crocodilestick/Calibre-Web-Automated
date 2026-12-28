<script lang="ts">
	// <foliate-view> as a Svelte component. It opens one book, restores a place,
	// keeps the renderer in step with `settings` and reports every move.
	import { onMount, untrack } from 'svelte';
	import {
		OVERLAYER_URL,
		createView,
		loadFoliate,
		type FoliateBook,
		type FoliateView,
		type RelocateDetail,
		type SearchEvent
	} from '$lib/reader/foliate';
	import type { OpenAt } from '$lib/reader/position';
	import { THEMES, bookCSS, markBookStyles, rendererAttributes, scaleBookResource, setBookStyles, type ReaderSettings } from '$lib/reader/settings';
	import { inkOf, trimRange, type Selected } from '$lib/reader/highlights';
	import { findRange, type Mark } from '$lib/reader/marks';
	import { textOf } from '$lib/reader/touch-select';
	import TouchSelection, { type Picked } from './TouchSelection.svelte';
	import { wheelTurner } from '$lib/reader/wheel';

	let {
		url,
		openAt,
		settings,
		onready,
		onrelocate,
		onerror,
		ontap,
		onkey,
		marks = [],
		onmark,
		onselect,
		selectable = false
	}: {
		url: string;
		openAt: OpenAt;
		settings: ReaderSettings;
		onready?: (book: FoliateBook) => void;
		onrelocate?: (detail: RelocateDetail) => void;
		onerror?: (error: unknown) => void;
		/** A tap or click on the page that is not on a link or a highlight and does not
		 * start or end a selection. `at`: how far across the page, 0 (left) to 1. */
		ontap?: (at: number) => void;
		/** Keys pressed while the book's page has focus. */
		onkey?: (e: KeyboardEvent) => void;
		/** Highlights to mark wherever their text is found. */
		marks?: Mark[];
		/** A marked highlight was tapped, `y` pixels down the window. */
		onmark?: (mark: Mark, y: number) => void;
		/** Words were selected and the pointer let go; null once nothing is selected. */
		onselect?: (selected: Selected | null) => void;
		/** Whether selecting words leads anywhere. If not, the browser's own is left alone. */
		selectable?: boolean;
	} = $props();

	// CFI of each drawn mark -> the mark. A section gets a fresh overlay each time it
	// loads, so it is searched again then; adding the same CFI twice replaces it.
	const drawn = new Map<string, Mark>();
	let markedCount = $state(0);
	// Search matches: every hit gets a light wash, the one jumped to an outline.
	const SEARCH_COLOR = 'rgb(54, 160, 140)';
	let Overlay: Record<string, unknown> | null = null;
	let shownHit: string | null = null;

	async function markSection(v: FoliateView, index: number) {
		if (!marks.length) return;
		const doc = v.renderer.getContents?.().find((c) => c.index === index)?.doc;
		if (!doc) return;
		const list = marks;
		for (const mark of list) {
			if (marks !== list) return; // changed meanwhile: the effect below starts over
			let cfi = mark.cfi;
			if (cfi) {
				let target: { index: number } | null = null;
				try {
					target = v.resolveNavigation(cfi);
				} catch {
					continue; // not a CFI this book has
				}
				if (target?.index !== index) continue;
			} else {
				const range = findRange(doc, mark.text);
				if (!range) continue;
				cfi = v.getCFI(index, range);
			}
			drawn.set(cfi, mark);
			await v.addAnnotation({ value: cfi });
			markedCount = drawn.size;
		}
	}

	$effect(() => {
		// New marks (they load after the book, or were just made): search the sections already
		// on screen again. Changed ones are new objects, so the old are taken off first.
		const list = marks;
		const v = view;
		if (!v) return;
		for (const [cfi, mark] of drawn) {
			if (list.includes(mark)) continue;
			drawn.delete(cfi);
			void v.deleteAnnotation({ value: cfi })?.catch?.(() => {});
		}
		markedCount = drawn.size;
		for (const c of v.renderer.getContents?.() ?? []) void markSection(v, c.index);
	});

	let host = $state<HTMLDivElement>()!;
	let view = $state<FoliateView | null>(null);

	// #386: the wheel turns pages in page mode (in reading order, so right-to-left books too).
	const onwheel = wheelTurner(
		(direction) => (direction > 0 ? view?.next() : view?.prev()),
		() => settings.flow === 'paginated'
	);

	export function prev() {
		return view?.goLeft();
	}
	export function next() {
		return view?.goRight();
	}
	export function goTo(href: string) {
		return view?.goTo(href);
	}
	export function goToFraction(fraction: number) {
		return view?.goToFraction(fraction);
	}
	/** Searches the whole book; matches are marked as their sections load. */
	export async function* search(query: string, opts: { matchCase?: boolean; matchWholeWords?: boolean } = {}): AsyncGenerator<SearchEvent> {
		const v = view;
		if (!v) return;
		await hideHit();
		yield* v.search({ query, ...opts, draw: Overlay?.highlight, drawOptions: { color: SEARCH_COLOR } });
	}
	export function clearSearch() {
		void hideHit();
		view?.clearSearch();
	}
	/** Turns to one match and outlines it. */
	export async function showHit(cfi: string) {
		const v = view;
		if (!v) return;
		await hideHit();
		await v.goTo(cfi);
		shownHit = cfi;
		await v.addAnnotation({ value: cfi });
	}
	async function hideHit() {
		const old = shownHit;
		shownHit = null;
		if (!old) return;
		await view?.deleteAnnotation({ value: old })?.catch?.(() => {});
		// A match that is itself a highlight: put the highlight back.
		if (drawn.has(old)) await view?.addAnnotation({ value: old })?.catch?.(() => {});
	}

	// ---- selecting words -------------------------------------------------------
	const SETTLE = 250;
	let selecting: Document | null = null;
	let settleTimer: ReturnType<typeof setTimeout> | undefined;

	export function clearSelection() {
		selecting?.getSelection()?.removeAllRanges();
		touch?.clear();
		dropSelection();
	}
	function dropSelection() {
		clearTimeout(settleTimer);
		if (!selecting) return;
		selecting = null;
		onselect?.(null);
	}
	const hasSelection = (doc: Document) => doc.getSelection()?.type === 'Range';

	function reportSelection(v: FoliateView, doc: Document, index: number) {
		const sel = doc.getSelection();
		const range = sel?.type === 'Range' ? trimRange(sel.getRangeAt(0)) : null;
		const frame = doc.defaultView?.frameElement?.getBoundingClientRect();
		if (!sel || !range || !frame) return dropSelection();
		// Soft hyphens are the page's, not the words'.
		const text = sel.toString().replace(/\u00ad/g, '').trim();
		if (!text) return dropSelection();
		const r = range.getBoundingClientRect();
		selecting = doc;
		onselect?.({
			cfi: v.getCFI(index, range),
			text,
			box: { left: frame.left + r.left, right: frame.left + r.right, top: frame.top + r.top, bottom: frame.top + r.bottom }
		});
	}

	function watchSelection(v: FoliateView, doc: Document, index: number) {
		let down = false;
		const settle = (wait: number) => {
			clearTimeout(settleTimer);
			settleTimer = setTimeout(() => !down && reportSelection(v, doc, index), wait);
		};
		doc.addEventListener('pointerdown', (e) => (down = e.pointerType === 'mouse'));
		// The button may be let go outside the book's frame.
		const up = () => {
			if (!down) return;
			down = false;
			if (hasSelection(doc)) settle(0);
		};
		doc.addEventListener('pointerup', up);
		doc.documentElement.addEventListener('mouseenter', (e) => (e as MouseEvent).buttons === 0 && up());
		doc.addEventListener('selectionchange', () => {
			if (hasSelection(doc)) settle(SETTLE);
			else if (selecting === doc) dropSelection();
			else clearTimeout(settleTimer);
		});
		// foliate drags the page with the finger, even one that is extending a selection.
		const hold = (e: Event) => hasSelection(doc) && e.stopImmediatePropagation();
		doc.addEventListener('touchmove', hold, { capture: true, passive: true });
	}

	// ---- selecting words with a finger -------------------------------------------
	let touch = $state<TouchSelection<number>>();

	function reportTouch(picked: Picked<number>) {
		const range = trimRange(picked.range);
		if (!view || !range) return clearSelection();
		selecting = picked.doc;
		onselect?.({ cfi: view.getCFI(picked.tag, range), text: textOf(range), touch: true, box: picked.box });
	}

	/** The page moved or changed size. The words may be elsewhere now, or out of sight. */
	const onMoved = () => touch?.moved();

	function tapAt(x: number) {
		const box = host.getBoundingClientRect();
		ontap?.((x - box.left) / box.width);
	}

	function apply(v: FoliateView, s: ReaderSettings) {
		const r = v.renderer;
		if (!r) return;
		for (const [name, value] of Object.entries(rendererAttributes(s))) r.setAttribute(name, value);
		// The reader's own accent: the palette's at night, the page's on light pages.
		const accent = getComputedStyle(host).getPropertyValue('--cwa-accent').trim();
		r.setStyles?.(bookCSS(s, undefined, accent));
		for (const c of r.getContents?.() ?? []) if (c.doc) setBookStyles(c.doc, s.bookStyles);
	}

	$effect(() => {
		// Reads every field so a change to any of them re-applies.
		const s = { ...settings };
		const v = view;
		// Applying them lays the page out again, which moves a selection: not a reason to
		// apply them once more.
		if (v) untrack(() => apply(v, s));
	});

	onMount(() => {
		let closed = false;
		let el: FoliateView | null = null;
		let tappedMark = false;

		(async () => {
			try {
				await loadFoliate();
				if (closed) return;
				el = createView();
				el.style.display = 'block';
				el.style.width = '100%';
				el.style.height = '100%';
				host.append(el);
				await el.open(url);
				if (closed) return;
				const book = el.book;
				// A broken resource inside the book should leave a gap, not stop the book.
				// Fixed font sizes are made to follow the Text size setting on the way.
				book.transformTarget?.addEventListener('data', (e) => {
					const detail = (e as CustomEvent<{ data: unknown; type: string }>).detail;
					const type = detail.type;
					detail.data = Promise.resolve(detail.data).then((data) => scaleBookResource(data, type)).catch((err) => {
						console.error(err);
						return '';
					});
				});
				el.addEventListener('relocate', (e) => {
					onrelocate?.((e as CustomEvent<RelocateDetail>).detail);
					onMoved();
				});
				const { Overlayer } = await import(/* @vite-ignore */ OVERLAYER_URL);
				Overlay = Overlayer;
				el.addEventListener('create-overlay', (e) => {
					// Fired just before the section's overlay is attached: mark it right after.
					const index = (e as CustomEvent<{ index: number }>).detail.index;
					setTimeout(() => {
						if (el && !closed) void markSection(el, index);
					});
				});
				el.addEventListener('draw-annotation', (e) => {
					const { draw, annotation } = (e as CustomEvent<{ draw: (fn: unknown, opts: unknown) => void; annotation: { value: string } }>).detail;
					if (annotation.value === shownHit) draw(Overlayer.outline, { color: SEARCH_COLOR, width: 2, radius: 3 });
					else {
						const mark = drawn.get(annotation.value);
						const line = ['underline', 'strikethrough', 'squiggly'].find((s) => s === mark?.style);
						draw(Overlayer[line ?? 'highlight'], { color: inkOf(mark?.color) });
					}
				});
				el.addEventListener('show-annotation', (e) => {
					const { value, range } = (e as CustomEvent<{ value: string; range: Range }>).detail;
					const mark = drawn.get(value);
					// A drag that ends on a highlight is a selection, not a tap on it.
					const doc = range.startContainer.ownerDocument!;
					if (!mark || touch?.active() || hasSelection(doc)) return;
					tappedMark = true;
					const frame = doc.defaultView?.frameElement?.getBoundingClientRect();
					onmark?.(mark, (frame?.top ?? 0) + range.getBoundingClientRect().bottom);
				});
				el.addEventListener('wheel', onwheel, { passive: false });
				// The margins around the page; clicks on the text stay in the book's frame.
				el.addEventListener('click', (ce) => (touch?.active() ? clearSelection() : tapAt(ce.clientX)));
				el.addEventListener('load', (e) => {
					const { doc, index } = (e as CustomEvent<{ doc: Document; index: number }>).detail;
					markBookStyles(doc);
					setBookStyles(doc, settings.bookStyles);
					doc.addEventListener('wheel', onwheel, { passive: false });
					doc.addEventListener('keydown', (ke) => onkey?.(ke));
					if (selectable && matchMedia('(pointer: coarse)').matches) {
						doc.documentElement.classList.add('cwa-touch');
						touch?.watch(doc, index);
					}
					if (selectable && el) watchSelection(el, doc, index);
					let dismissing = false;
					doc.addEventListener('pointerdown', () => (dismissing = selecting === doc), { capture: true });
					doc.addEventListener('click', (ce) => {
						if (touch?.active()) return clearSelection();
						if ((ce.target as Element | null)?.closest?.('a') || dismissing || hasSelection(doc)) return;
						const x = (doc.defaultView?.frameElement?.getBoundingClientRect().left ?? 0) + ce.clientX;
						// After foliate's own click listener has said whether a highlight was hit.
						setTimeout(() => {
							if (!tappedMark) tapAt(x);
							tappedMark = false;
						});
					});
				});
				// Scrolled flow, and any change of size or text settings.
				el.renderer.addEventListener('scroll', onMoved);
				apply(el, settings);
				view = el;
				onready?.(book);
				if ('fraction' in openAt) await el.goToFraction(openAt.fraction);
				else
					await el.init(openAt).catch(async (err) => {
						console.warn('Saved position could not be restored', err);
						await el?.init({ showTextStart: true });
					});
			} catch (err) {
				if (!closed) onerror?.(err);
			}
		})();

		return () => {
			closed = true;
			clearTimeout(settleTimer);
			try {
				el?.close();
			} catch {
				// Already torn down.
			}
			el?.remove();
			view = null;
		};
	});
</script>

<div class="relative h-full w-full">
	<div bind:this={host} class="host h-full w-full" class:dark={THEMES[settings.theme].dark} data-marked={markedCount}></div>
	<TouchSelection
		bind:this={touch}
		{host}
		dark={THEMES[settings.theme].dark}
		turn={settings.flow === 'paginated' ? (side) => (side < 0 ? view?.goLeft() : view?.goRight()) : undefined}
		ongrow={() => onselect?.(null)}
		onpick={reportTouch}
		onlost={clearSelection}
	/>
</div>

<style>
	/* Read by foliate's overlay, inside its shadow root. */
	.host {
		--overlayer-highlight-opacity: 0.45;
		/* Tint the page and leave the letters their colour. */
		--overlayer-highlight-blend-mode: multiply;
	}
	.host.dark {
		--overlayer-highlight-opacity: 0.4;
		--overlayer-highlight-blend-mode: screen;
	}
</style>
