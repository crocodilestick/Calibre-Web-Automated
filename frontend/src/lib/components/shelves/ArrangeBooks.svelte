<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import { shelves, type BookListItem } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { Task } from '$lib/task.svelte';
	import { autoScrollStep, gapAt, gapToIndex, isNoopGap, moveItem } from './reorder';

	/**
	 * The whole shelf in stored order. Reorder by dragging a row's handle (mouse or touch, Pointer
	 * Events), with the handle from the keyboard (Space to lift, arrows to move, Space/Enter to drop,
	 * Escape to cancel), or with the up/down buttons; books can also be taken off the shelf.
	 */
	let { shelfId, onchanged, ondone }: { shelfId: number; onchanged: () => void; ondone: () => void } = $props();

	const PER_PAGE = 200; // MAX_PER_PAGE
	let books = $state<BookListItem[]>([]);
	let original: number[] = [];
	let loading = $state(true);
	let loadError = $state('');
	let removing = $state<number | null>(null);
	const save = new Task();
	const remove = new Task();

	const dirty = $derived(books.map((b) => b.id).join() !== original.join());

	async function load() {
		loading = true;
		loadError = '';
		try {
			const all: BookListItem[] = [];
			for (let page = 1; ; page++) {
				// Every book: the saved order puts books left out of it last.
				const res = await shelves.get(shelfId, { page, per_page: PER_PAGE, sort: 'stored' }, { wholeLibrary: true });
				all.push(...res.books.items);
				if (page >= res.books.pages) break;
			}
			books = all;
			original = all.map((b) => b.id);
		} catch (e) {
			loadError = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}
	onMount(load);

	function move(i: number, delta: number) {
		const j = i + delta;
		if (j < 0 || j >= books.length) return;
		books = moveItem(books, i, j);
		announce(`${books[j].title} moved to position ${j + 1} of ${books.length}.`);
	}

	// ---- live announcements -------------------------------------------------------------
	let liveMessage = $state('');
	function announce(msg: string) {
		// Clear first so repeating the same sentence is still read out.
		liveMessage = '';
		requestAnimationFrame(() => (liveMessage = msg));
	}

	// ---- pointer drag ---------------------------------------------------------------------
	let listEl = $state<HTMLOListElement>();
	let drag = $state<{ from: number; id: number; pointerId: number; gap: number; dy: number } | null>(null);
	let startY = 0;
	let startScroll = 0;
	let lastY = 0;
	let frame = 0;

	function rows(): HTMLElement[] {
		return listEl ? Array.from(listEl.querySelectorAll<HTMLElement>(':scope > li[data-row]')) : [];
	}

	function updateGap() {
		if (!drag) return;
		drag.dy = lastY - startY + (window.scrollY - startScroll);
		const mids = rows().map((el, i) => {
			const r = el.getBoundingClientRect();
			// The dragged row is translated; measure where it really sits.
			const shift = i === drag!.from ? drag!.dy : 0;
			return r.top - shift + r.height / 2;
		});
		drag.gap = gapAt(mids, lastY);
	}

	function tickScroll() {
		frame = 0;
		if (!drag) return;
		const step = autoScrollStep(lastY, window.innerHeight);
		if (step) {
			window.scrollBy(0, step);
			updateGap();
		}
		frame = requestAnimationFrame(tickScroll);
	}

	function onPointerDown(e: PointerEvent, i: number) {
		if (e.button !== 0 || kb) return;
		e.preventDefault();
		(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
		startY = lastY = e.clientY;
		startScroll = window.scrollY;
		drag = { from: i, id: books[i].id, pointerId: e.pointerId, gap: i, dy: 0 };
		frame = requestAnimationFrame(tickScroll);
	}

	function onPointerMove(e: PointerEvent) {
		if (!drag || e.pointerId !== drag.pointerId) return;
		lastY = e.clientY;
		updateGap();
	}

	function endDrag(e: PointerEvent, commit: boolean) {
		if (!drag || e.pointerId !== drag.pointerId) return;
		const { from, gap } = drag;
		drag = null;
		if (frame) cancelAnimationFrame(frame);
		frame = 0;
		if (commit && !isNoopGap(from, gap)) {
			const to = gapToIndex(from, gap);
			const title = books[from].title;
			books = moveItem(books, from, to);
			announce(`${title} moved to position ${to + 1} of ${books.length}.`);
		}
	}

	onDestroy(() => {
		if (frame) cancelAnimationFrame(frame);
	});

	/** Where to draw the brass drop line: before row `gap`, or after the last row. */
	const indicator = $derived.by(() => {
		if (!drag || isNoopGap(drag.from, drag.gap)) return null;
		return drag.gap < books.length ? { index: drag.gap, after: false } : { index: books.length - 1, after: true };
	});

	// ---- keyboard lift / move / drop ------------------------------------------------------
	let kb = $state<{ id: number; snapshot: BookListItem[] } | null>(null);

	async function focusHandle(id: number) {
		await tick();
		listEl?.querySelector<HTMLElement>(`[data-handle="${id}"]`)?.focus();
	}

	function kbMove(i: number, to: number) {
		const j = Math.max(0, Math.min(books.length - 1, to));
		if (j === i) return;
		const book = books[i];
		books = moveItem(books, i, j);
		announce(`${book.title}, position ${j + 1} of ${books.length}.`);
		focusHandle(book.id);
	}

	function onHandleKey(e: KeyboardEvent, i: number) {
		const book = books[i];
		if (!kb) {
			if (e.key === ' ' || e.key === 'Enter') {
				e.preventDefault();
				kb = { id: book.id, snapshot: books };
				announce(
					`Lifted ${book.title}, position ${i + 1} of ${books.length}. Use the arrow keys to move, Space or Enter to drop, Escape to cancel.`
				);
			}
			return;
		}
		switch (e.key) {
			case 'ArrowUp':
			case 'ArrowLeft':
				e.preventDefault();
				kbMove(i, i - 1);
				break;
			case 'ArrowDown':
			case 'ArrowRight':
				e.preventDefault();
				kbMove(i, i + 1);
				break;
			case 'Home':
				e.preventDefault();
				kbMove(i, 0);
				break;
			case 'End':
				e.preventDefault();
				kbMove(i, books.length - 1);
				break;
			case ' ':
			case 'Enter':
				e.preventDefault();
				kb = null;
				announce(`Dropped ${book.title} at position ${i + 1} of ${books.length}.`);
				break;
			case 'Escape':
				e.preventDefault();
				books = kb.snapshot;
				kb = null;
				announce(`Cancelled. ${book.title} is back at position ${books.findIndex((b) => b.id === book.id) + 1}.`);
				focusHandle(book.id);
				break;
			case 'Tab':
				kb = null;
				announce(`Dropped ${book.title} at position ${i + 1} of ${books.length}.`);
				break;
		}
	}

	function onHandleBlur(id: number) {
		// Focus moves briefly while the row is re-ordered; only drop when it really left.
		setTimeout(() => {
			if (kb?.id === id && document.activeElement?.getAttribute('data-handle') !== String(id)) kb = null;
		}, 0);
	}

	async function saveOrder() {
		const ids = books.map((b) => b.id);
		const ok = await save.run(() => shelves.order(shelfId, ids), 'Order saved.');
		if (ok) {
			original = ids;
			onchanged();
		}
	}

	async function removeBook(book: BookListItem) {
		removing = book.id;
		const ok = await remove.run(async () => {
			await shelves.removeBook(shelfId, book.id);
			return true;
		});
		removing = null;
		if (ok) {
			books = books.filter((b) => b.id !== book.id);
			original = original.filter((id) => id !== book.id);
			onchanged();
		}
	}
</script>

<section class="mb-10 rounded-xl border border-line bg-surface p-3 sm:p-5" aria-labelledby="arrange-heading">
	<div class="mb-4 flex flex-wrap items-center justify-between gap-3">
		<div>
			<h2 id="arrange-heading" class="font-serif text-2xl">Arrange the shelf</h2>
			<p class="text-xs text-subtle">Drag a book by its handle, or move it up or down, to set the “Shelf order”. You can also take books off the shelf.</p>
		</div>
		<div class="flex flex-wrap gap-2">
			<button class="btn-primary" disabled={!dirty || save.busy} onclick={saveOrder}>
				{save.busy ? 'Saving…' : 'Save order'}
			</button>
			<button class="btn-ghost" onclick={ondone}>{dirty ? 'Discard' : 'Done'}</button>
		</div>
	</div>

	{#if save.error}<Notice kind="error">{save.error}</Notice>{/if}
	{#if save.done && !dirty}<Notice kind="success">{save.done}</Notice>{/if}
	{#if remove.error}<Notice kind="error">{remove.error}</Notice>{/if}

	{#if loading}
		<p class="py-8 text-center text-sm text-muted" role="status">Loading the shelf…</p>
	{:else if loadError}
		<Notice kind="error">{loadError} <button class="underline" onclick={load}>Try again</button></Notice>
	{:else if !books.length}
		<p class="py-8 text-center font-serif text-muted italic">This shelf is empty.</p>
	{:else}
		<p class="sr-only" id="arrange-handle-help">
			Press Space to lift a book, the arrow keys to move it, Space or Enter to drop it, Escape to cancel.
		</p>
		<ol class="arrange-list divide-y divide-line" bind:this={listEl} class:dragging={drag !== null}>
			{#each books as book, i (book.id)}
				<li
					data-row
					class="arrange-row relative flex items-center gap-2 py-2 sm:gap-3"
					class:lifted={drag?.id === book.id || kb?.id === book.id}
					class:drop-before={indicator && indicator.index === i && !indicator.after}
					class:drop-after={indicator && indicator.index === i && indicator.after}
					style:transform={drag?.id === book.id ? `translateY(${drag.dy}px)` : undefined}
				>
					<button
						type="button"
						class="drag-handle btn-ghost size-10 min-h-10 shrink-0 px-0"
						data-handle={book.id}
						aria-label="Reorder {book.title}, position {i + 1} of {books.length}"
						aria-describedby="arrange-handle-help"
						aria-pressed={kb?.id === book.id}
						title="Drag to reorder"
						onpointerdown={(e) => onPointerDown(e, i)}
						onpointermove={onPointerMove}
						onpointerup={(e) => endDrag(e, true)}
						onpointercancel={(e) => endDrag(e, false)}
						onlostpointercapture={(e) => endDrag(e, true)}
						onkeydown={(e) => onHandleKey(e, i)}
						onblur={() => onHandleBlur(book.id)}
					>
						<svg width="14" height="20" viewBox="0 0 14 20" aria-hidden="true" fill="currentColor">
							<circle cx="4" cy="4" r="1.6" /><circle cx="10" cy="4" r="1.6" />
							<circle cx="4" cy="10" r="1.6" /><circle cx="10" cy="10" r="1.6" />
							<circle cx="4" cy="16" r="1.6" /><circle cx="10" cy="16" r="1.6" />
						</svg>
					</button>
					<span class="w-6 shrink-0 text-right text-xs text-subtle tabular-nums">{i + 1}</span>
					<span class="w-9 shrink-0"><Cover src={book.cover_url} alt="" title={book.title} seed={book.id} /></span>
					<span class="min-w-0 flex-1">
						<span class="block truncate text-sm">{book.title}</span>
						<span class="block truncate text-xs text-subtle">{book.authors.join(', ')}</span>
					</span>
					<span class="flex shrink-0 items-center">
						<button
							class="btn-ghost size-10 min-h-10 px-0"
							aria-label="Move {book.title} up"
							disabled={i === 0}
							onclick={() => move(i, -1)}
						>
							<Icon name="chevron_down" size={18} class="rotate-180" />
						</button>
						<button
							class="btn-ghost size-10 min-h-10 px-0"
							aria-label="Move {book.title} down"
							disabled={i === books.length - 1}
							onclick={() => move(i, 1)}
						>
							<Icon name="chevron_down" size={18} />
						</button>
						<button
							class="btn-ghost size-10 min-h-10 px-0 text-danger"
							aria-label="Remove {book.title} from shelf"
							title="Remove from shelf"
							disabled={removing !== null}
							onclick={() => removeBook(book)}
						>
							<Icon name="x" size={18} class={removing === book.id ? 'animate-pulse' : ''} />
						</button>
					</span>
				</li>
			{/each}
		</ol>
	{/if}
	<p class="sr-only" aria-live="assertive" aria-atomic="true">{liveMessage}</p>
</section>

<style>
	/* The handle alone swallows touch gestures, so the page still scrolls from anywhere else. */
	.drag-handle {
		touch-action: none;
		cursor: grab;
		color: var(--color-subtle, currentColor);
	}
	.dragging,
	.dragging .drag-handle {
		cursor: grabbing;
		user-select: none;
		-webkit-user-select: none;
	}
	.arrange-row.lifted {
		z-index: 2;
		background: var(--color-surface-2, var(--color-surface));
		box-shadow:
			0 0 0 1px var(--color-accent),
			0 10px 24px -10px rgb(0 0 0 / 0.7);
		border-radius: 0.5rem;
	}
	.arrange-row.lifted .drag-handle {
		color: var(--color-accent);
	}
	/* Brass drop line, like a bookmark ribbon laid across the plank. */
	.arrange-row.drop-before::before,
	.arrange-row.drop-after::after {
		content: '';
		position: absolute;
		left: 0;
		right: 0;
		height: 3px;
		border-radius: 2px;
		background: var(--color-accent);
		box-shadow: 0 0 8px color-mix(in srgb, var(--color-accent) 60%, transparent);
		pointer-events: none;
	}
	.arrange-row.drop-before::before {
		top: -2px;
	}
	.arrange-row.drop-after::after {
		bottom: -2px;
	}
	@media (prefers-reduced-motion: no-preference) {
		.arrange-row.lifted:not([style*='transform']) {
			transition: box-shadow 120ms ease;
		}
	}
</style>
