<script module lang="ts">
	/** Words selected with a finger. `box` is in window coordinates. */
	export interface Picked<Tag> {
		doc: Document;
		tag: Tag;
		range: Range;
		box: { left: number; right: number; top: number; bottom: number };
	}
</script>

<script lang="ts" generics="Tag">
	// A long press selects a word in a page inside a frame, dragging and the two handles
	// make it more. Why not the browser's own selection: see touch-select.ts.
	import { onMount } from 'svelte';
	import { spanOf, wordAt as wordIn } from '$lib/reader/touch-select';

	let {
		host,
		dark = false,
		turn,
		wordAt = wordIn,
		rectsOf = (range) => [...range.getClientRects()],
		ongrow,
		onpick,
		onlost
	}: {
		/** What this covers; the frame is inside it. */
		host: HTMLElement;
		dark?: boolean;
		/** Turns the page, when words held at its side go on to the next. */
		turn?: (side: -1 | 1) => unknown;
		wordAt?: (doc: Document, x: number, y: number) => Range | null;
		rectsOf?: (range: Range) => { left: number; top: number; width: number; height: number }[];
		/** The finger is down and may still change the words. */
		ongrow: () => void;
		onpick: (picked: Picked<Tag>) => void;
		/** Nothing of the selection is left to show. */
		onlost: () => void;
	} = $props();

	export const active = () => !!touch;
	export function clear() {
		touch = null;
	}
	onMount(() => () => clearInterval(turnTimer));

	const LONG_PRESS = 420;
	const SLOP = 10;
	const EDGE = 26; // held this close to a side, the page turns
	const TURN_EVERY = 900;
	interface Spot {
		x: number;
		y: number;
	}
	/** The finger's selection. `fixed` is the word it grows from, `range` all of it. */
	let touch = $state.raw<{ doc: Document; tag: Tag; fixed: Range; range: Range } | null>(null);
	let dragging = $state(false);
	/** Counts page moves and resizes, after which the words are drawn elsewhere. */
	let moves = $state(0);
	let finger: Spot = { x: 0, y: 0 };
	let growing = 0;
	let turnTimer: ReturnType<typeof setInterval> | undefined;

	const frameOf = (doc: Document) => doc.defaultView?.frameElement?.getBoundingClientRect() ?? new DOMRect();

	/** What to draw: the words' boxes and the two handles, from the view's top left. */
	const drawnTouch = $derived.by(() => {
		void moves;
		if (!touch) return null;
		const f = frameOf(touch.doc);
		const h = host.getBoundingClientRect();
		const rects = rectsOf(touch.range)
			.filter((r) => r.width > 0 && r.height > 0)
			.map((r) => ({ left: f.left + r.left - h.left, top: f.top + r.top - h.top, width: r.width, height: r.height }));
		if (!rects.length) return null;
		const a = rects[0];
		const z = rects[rects.length - 1];
		const seen = rects.filter((r) => r.left < h.width && r.left + r.width > 0 && r.top < h.height && r.top + r.height > 0);
		return { rects: seen, start: { x: a.left, y: a.top, h: a.height }, end: { x: z.left + z.width, y: z.top, h: z.height } };
	});

	function report() {
		const d = drawnTouch;
		if (!touch || !d?.rects.length) return onlost();
		const h = host.getBoundingClientRect();
		onpick({
			doc: touch.doc,
			tag: touch.tag,
			range: touch.range,
			box: {
				left: h.left + Math.min(...d.rects.map((r) => r.left)),
				right: h.left + Math.max(...d.rects.map((r) => r.left + r.width)),
				top: h.top + Math.min(...d.rects.map((r) => r.top)),
				bottom: h.top + Math.max(...d.rects.map((r) => r.top + r.height))
			}
		});
	}

	function grow() {
		cancelAnimationFrame(growing);
		growing = requestAnimationFrame(() => {
			if (!touch) return;
			const f = frameOf(touch.doc);
			const word = wordAt(touch.doc, finger.x - f.left, finger.y - f.top);
			if (word) touch = { ...touch, range: spanOf(touch.fixed, word) };
		});
	}

	function startDrag() {
		dragging = true;
		ongrow(); // the menu waits until the finger lifts
		clearInterval(turnTimer);
		if (!turn) return;
		let since = 0;
		turnTimer = setInterval(() => {
			const h = host.getBoundingClientRect();
			const side = finger.x < h.left + EDGE ? -1 : finger.x > h.right - EDGE ? 1 : 0;
			since = side ? since + 100 : 0;
			if (since < TURN_EVERY) return;
			since = 0;
			void Promise.resolve(turn?.(side < 0 ? -1 : 1)).then(grow);
		}, 100);
	}

	function endDrag() {
		dragging = false;
		clearInterval(turnTimer);
		cancelAnimationFrame(growing);
		report();
	}

	/** Listens for a long press in a page. `tag` comes back with what is picked there. */
	export function watch(doc: Document, tag: Tag) {
		let timer: ReturnType<typeof setTimeout> | undefined;
		let from: Spot = { x: 0, y: 0 };
		let mine = false;
		const spot = (e: TouchEvent): Spot => {
			const f = frameOf(doc);
			return { x: f.left + e.changedTouches[0].clientX, y: f.top + e.changedTouches[0].clientY };
		};
		doc.addEventListener(
			'touchstart',
			(e) => {
				clearTimeout(timer);
				if (e.touches.length > 1 || mine) return;
				from = finger = spot(e);
				timer = setTimeout(() => {
					const f = frameOf(doc);
					const word = wordAt(doc, finger.x - f.left, finger.y - f.top);
					if (!word) return;
					mine = true;
					navigator.vibrate?.(12);
					touch = { doc, tag, fixed: word, range: word };
					startDrag();
				}, LONG_PRESS);
			},
			{ capture: true, passive: true }
		);
		// Ahead of the page's own listeners, which would drag it along.
		doc.addEventListener(
			'touchmove',
			(e) => {
				finger = spot(e);
				if (!mine) {
					if (Math.hypot(finger.x - from.x, finger.y - from.y) > SLOP) clearTimeout(timer);
					return;
				}
				e.preventDefault();
				e.stopImmediatePropagation();
				grow();
			},
			{ capture: true, passive: false }
		);
		const lift = (e: TouchEvent) => {
			clearTimeout(timer);
			if (!mine) return;
			mine = false;
			e.preventDefault(); // no click follows
			e.stopImmediatePropagation();
			endDrag();
		};
		doc.addEventListener('touchend', lift, { capture: true, passive: false });
		doc.addEventListener('touchcancel', lift, { capture: true, passive: false });
		doc.addEventListener('contextmenu', (e) => mine && e.preventDefault());
	}

	/** A handle under the finger: the other end stays, this one follows a little above it. */
	function handleDown(e: PointerEvent, end: 'start' | 'end') {
		const d = drawnTouch;
		if (!touch || !d) return;
		e.preventDefault();
		const knob = e.currentTarget as HTMLElement;
		knob.setPointerCapture(e.pointerId);
		const h = host.getBoundingClientRect();
		const p = d[end];
		// The grabbed end's words, just inside it, and the word at the other end to grow from.
		const dx = h.left + p.x + (end === 'start' ? 2 : -2) - e.clientX;
		const dy = h.top + p.y + p.h / 2 - e.clientY;
		const fixed = touch.range.cloneRange();
		fixed.collapse(end === 'end');
		touch = { ...touch, fixed };
		finger = { x: e.clientX + dx, y: e.clientY + dy };
		startDrag();
		const move = (m: PointerEvent) => {
			finger = { x: m.clientX + dx, y: m.clientY + dy };
			grow();
		};
		const up = () => {
			knob.removeEventListener('pointermove', move);
			knob.removeEventListener('pointerup', up);
			knob.removeEventListener('pointercancel', up);
			endDrag();
		};
		knob.addEventListener('pointermove', move);
		knob.addEventListener('pointerup', up);
		knob.addEventListener('pointercancel', up);
	}

	/** The page moved or changed size. The words may be elsewhere now, or out of sight. */
	export function moved() {
		if (!touch) return;
		moves++;
		if (!dragging) report();
	}
</script>

{#if drawnTouch}
	<div class="pointer-events-none absolute inset-0 z-10 overflow-hidden" data-touch-selection>
		{#each drawnTouch.rects as r, i (i)}
			<div class="wash" class:dark={dark} style="left:{r.left}px;top:{r.top}px;width:{r.width}px;height:{r.height}px"></div>
		{/each}
		{#each ['start', 'end'] as const as end (end)}
			{@const p = drawnTouch[end]}
			<div
				class="handle {end}"
				style="left:{p.x}px;top:{p.y + p.h}px;--line:{p.h}px"
				data-handle={end}
				aria-hidden="true"
				onpointerdown={(e) => handleDown(e, end)}
			></div>
		{/each}
	</div>
{/if}

<style>
	/* The finger's selection, in the accent colour like every other one. */
	.wash {
		position: absolute;
		background: var(--cwa-accent);
		opacity: 0.35;
		mix-blend-mode: multiply;
	}
	.wash.dark {
		mix-blend-mode: screen;
	}
	/* A 48px target; the knob and the stem along the line are drawn in it. */
	.handle {
		position: absolute;
		width: 3rem;
		height: 3rem;
		pointer-events: auto;
		touch-action: none;
		cursor: grab;
	}
	.handle.start {
		transform: translateX(-75%);
	}
	.handle.end {
		transform: translateX(-25%);
	}
	.handle::before,
	.handle::after {
		content: '';
		position: absolute;
		background: var(--cwa-accent);
	}
	.handle::before {
		top: 0;
		width: 1.25rem;
		height: 1.25rem;
		box-shadow: 0 1px 4px rgb(0 0 0 / 0.4);
	}
	.handle::after {
		width: 2px;
		height: var(--line);
		bottom: 100%;
	}
	.handle.start::before {
		right: 25%;
		border-radius: 999px 0 999px 999px;
	}
	.handle.start::after {
		right: 25%;
	}
	.handle.end::before {
		left: 25%;
		border-radius: 0 999px 999px 999px;
	}
	.handle.end::after {
		left: 25%;
	}
</style>
