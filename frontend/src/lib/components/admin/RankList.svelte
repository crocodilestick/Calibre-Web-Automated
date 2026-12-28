<script lang="ts">
	import { onDestroy, tick, type Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { autoScrollStep, gapAt, gapToIndex, isNoopGap, moveItem } from '$lib/components/shelves/reorder';

	/**
	 * A ranked list: drag a row by its handle (mouse or touch), lift it with the keyboard
	 * (Space, arrows, Space to drop, Escape to cancel), or use the up/down buttons.
	 * With `enabled`, each row also gets an on/off switch. Phones have no room for the switch
	 * and the arrows on one line, so there a tap on the handle swaps one for the other.
	 */
	let {
		order = $bindable(),
		labels,
		enabled,
		ontoggle,
		name,
		top = 'Most preferred',
		bottom = 'Least preferred',
		note,
		trailing,
		numbered = true,
		onchange
	}: {
		order: string[];
		labels: Record<string, string>;
		enabled?: Record<string, boolean>;
		/** What a row is, for screen readers: "provider", "format". */
		name: string;
		top?: string;
		bottom?: string;
		/** A short status beside the name; on phones it sits under it. */
		note?: Snippet<[string]>;
		trailing?: Snippet<[string, number]>;
		/** Show each row's position number; off where width is tight (the sidebar). */
		numbered?: boolean;
		ontoggle?: (id: string, on: boolean) => void;
		onchange?: (order: string[]) => void;
	} = $props();

	const uid = $props.id();
	const label = (id: string) => labels[id] ?? id;

	function commit(next: string[]) {
		order = next;
		onchange?.(next);
	}

	let liveMessage = $state('');
	function announce(msg: string) {
		liveMessage = '';
		requestAnimationFrame(() => (liveMessage = msg));
	}

	function move(i: number, delta: number) {
		const j = i + delta;
		if (j < 0 || j >= order.length) return;
		const id = order[i];
		commit(moveItem(order, i, j));
		announce(`${label(id)} moved to position ${j + 1} of ${order.length}.`);
	}

	// ---- pointer drag -------------------------------------------------------------------
	let listEl = $state<HTMLOListElement>();
	let drag = $state<{ from: number; id: string; pointerId: number; gap: number; dy: number } | null>(null);
	/** The row whose arrows show on a phone. */
	let picked = $state<string | null>(null);
	let dragged = false;
	let startY = 0;
	let startScroll = 0;
	let lastY = 0;
	let frame = 0;

	function updateGap() {
		if (!drag || !listEl) return;
		drag.dy = lastY - startY + (window.scrollY - startScroll);
		const rows = Array.from(listEl.querySelectorAll<HTMLElement>(':scope > li[data-row]'));
		const mids = rows.map((el, i) => {
			const r = el.getBoundingClientRect();
			return r.top - (i === drag!.from ? drag!.dy : 0) + r.height / 2;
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
		dragged = false;
		drag = { from: i, id: order[i], pointerId: e.pointerId, gap: i, dy: 0 };
		frame = requestAnimationFrame(tickScroll);
	}

	function onPointerMove(e: PointerEvent) {
		if (!drag || e.pointerId !== drag.pointerId) return;
		lastY = e.clientY;
		if (Math.abs(lastY - startY) > 4) dragged = true;
		updateGap();
	}

	function onHandleClick(id: string) {
		if (dragged || kb) return;
		picked = picked === id ? null : id;
	}

	function endDrag(e: PointerEvent, ok: boolean) {
		if (!drag || e.pointerId !== drag.pointerId) return;
		const { from, gap, id } = drag;
		drag = null;
		if (frame) cancelAnimationFrame(frame);
		frame = 0;
		if (ok && !isNoopGap(from, gap)) {
			const to = gapToIndex(from, gap);
			commit(moveItem(order, from, to));
			announce(`${label(id)} moved to position ${to + 1} of ${order.length}.`);
		}
	}

	onDestroy(() => {
		if (frame) cancelAnimationFrame(frame);
	});

	const indicator = $derived.by(() => {
		if (!drag || isNoopGap(drag.from, drag.gap)) return null;
		return drag.gap < order.length ? { index: drag.gap, after: false } : { index: order.length - 1, after: true };
	});

	// ---- keyboard lift / move / drop ----------------------------------------------------
	let kb = $state<{ id: string; snapshot: string[] } | null>(null);

	async function focusHandle(id: string) {
		await tick();
		listEl?.querySelector<HTMLElement>(`[data-handle="${CSS.escape(id)}"]`)?.focus();
	}

	function kbMove(i: number, to: number) {
		const j = Math.max(0, Math.min(order.length - 1, to));
		if (j === i) return;
		const id = order[i];
		commit(moveItem(order, i, j));
		announce(`${label(id)}, position ${j + 1} of ${order.length}.`);
		focusHandle(id);
	}

	function onHandleKey(e: KeyboardEvent, i: number) {
		const id = order[i];
		if (!kb) {
			if (e.key === ' ' || e.key === 'Enter') {
				e.preventDefault();
				kb = { id, snapshot: order };
				announce(`Lifted ${label(id)}, position ${i + 1} of ${order.length}. Arrow keys move it, Space drops it, Escape cancels.`);
			}
			return;
		}
		const keys: Record<string, number> = { ArrowUp: i - 1, ArrowDown: i + 1, Home: 0, End: order.length - 1 };
		if (e.key in keys) {
			e.preventDefault();
			kbMove(i, keys[e.key]);
		} else if (e.key === ' ' || e.key === 'Enter' || e.key === 'Tab') {
			if (e.key !== 'Tab') e.preventDefault();
			kb = null;
			announce(`Dropped ${label(id)} at position ${i + 1} of ${order.length}.`);
		} else if (e.key === 'Escape') {
			e.preventDefault();
			commit(kb.snapshot);
			kb = null;
			announce(`Cancelled. ${label(id)} is back in place.`);
			focusHandle(id);
		}
	}

	function onHandleBlur(id: string) {
		setTimeout(() => {
			if (kb?.id === id && document.activeElement?.getAttribute('data-handle') !== id) kb = null;
		}, 0);
	}
</script>

<div class="rank-wrap rounded-md border border-line bg-surface-2/40">
	<p class="flex items-center gap-1.5 border-b border-line px-3 py-1.5 text-xs text-subtle">
		<Icon name="chevron_down" size={14} class="rotate-180 text-accent" />{top}
	</p>
	<p class="sr-only" id="{uid}-help">Press Space on a handle to lift a {name}, the arrow keys to move it, Space to drop it, Escape to cancel.</p>
	<ol class="divide-y divide-line" bind:this={listEl} class:dragging={drag !== null} aria-label="{name} ranking">
		{#each order as id, i (id)}
			{@const off = enabled && enabled[id] === false}
			{@const swapped = !!enabled && picked === id}
			<li
				data-row
				data-id={id}
				class="rank-row relative flex items-center gap-1 px-1 py-0.5 max-sm:min-h-13 sm:gap-3"
				class:lifted={drag?.id === id || kb?.id === id}
				class:drop-before={indicator && indicator.index === i && !indicator.after}
				class:drop-after={indicator && indicator.index === i && indicator.after}
				style:transform={drag?.id === id ? `translateY(${drag.dy}px)` : undefined}
			>
				<button
					type="button"
					class="drag-handle btn-ghost size-8 min-h-8 shrink-0 px-0 max-sm:h-11 {swapped ? 'max-sm:text-accent' : ''}"
					data-handle={id}
					aria-label="Reorder {label(id)}, position {i + 1} of {order.length}"
					aria-describedby="{uid}-help"
					aria-pressed={kb?.id === id}
					title="Drag to reorder"
					onpointerdown={(e) => onPointerDown(e, i)}
					onpointermove={onPointerMove}
					onpointerup={(e) => endDrag(e, true)}
					onpointercancel={(e) => endDrag(e, false)}
					onlostpointercapture={(e) => endDrag(e, true)}
					onclick={() => onHandleClick(id)}
					onkeydown={(e) => onHandleKey(e, i)}
					onblur={() => onHandleBlur(id)}
				>
					<svg width="12" height="18" viewBox="0 0 14 20" aria-hidden="true" fill="currentColor">
						<circle cx="4" cy="4" r="1.6" /><circle cx="10" cy="4" r="1.6" />
						<circle cx="4" cy="10" r="1.6" /><circle cx="10" cy="10" r="1.6" />
						<circle cx="4" cy="16" r="1.6" /><circle cx="10" cy="16" r="1.6" />
					</svg>
				</button>
				{#if numbered}<span class="w-4 shrink-0 text-right sm:w-5 text-xs text-subtle tabular-nums">{i + 1}</span>{/if}
				<span class="flex min-w-0 flex-1 max-sm:ml-1 max-sm:flex-col max-sm:items-start sm:items-center sm:gap-3">
					<span class="max-w-full min-w-0 truncate text-sm sm:flex-1 {off ? 'text-subtle line-through decoration-line' : ''}">{label(id)}</span>
					{#if note}{@render note(id)}{/if}
				</span>
				{#if trailing}<span class="contents {swapped ? 'max-sm:hidden' : ''}">{@render trailing(id, i)}</span>{/if}
				{#if enabled}
					<label class="flex shrink-0 cursor-pointer items-center gap-2 text-xs text-muted max-sm:h-11 max-sm:px-1 {swapped ? 'max-sm:hidden' : ''}">
						<span class="hidden sm:inline">{off ? 'Off' : 'On'}</span>
						<input
							type="checkbox"
							class="peer sr-only"
							checked={!off}
							aria-label="Use {label(id)}"
							onchange={(e) => ontoggle?.(id, e.currentTarget.checked)}
						/>
						<span
							aria-hidden="true"
							class="relative h-5 w-9 rounded-full bg-surface-3 transition-colors peer-checked:bg-accent peer-focus-visible:outline-2 peer-focus-visible:outline-focus after:absolute after:top-0.5 after:left-0.5 after:size-4 after:rounded-full after:bg-fg after:transition-transform peer-checked:after:translate-x-4 peer-checked:after:bg-accent-fg"
						></span>
					</label>
				{/if}
				<span class="flex shrink-0 {enabled && !swapped ? 'max-sm:hidden' : ''} {swapped ? 'max-sm:gap-1' : ''}">
					<button type="button" class="btn-ghost size-8 min-h-8 px-0 max-sm:h-11 {swapped ? 'max-sm:w-11' : ''}" aria-label="Move {label(id)} up" disabled={i === 0}
						onclick={() => move(i, -1)}><Icon name="chevron_down" size={16} class="rotate-180" /></button>
					<button type="button" class="btn-ghost size-8 min-h-8 px-0 max-sm:h-11 {swapped ? 'max-sm:w-11' : ''}" aria-label="Move {label(id)} down"
						disabled={i === order.length - 1} onclick={() => move(i, 1)}><Icon name="chevron_down" size={16} /></button>
				</span>
			</li>
		{/each}
	</ol>
	<p class="flex items-center gap-1.5 border-t border-line px-3 py-1.5 text-xs text-subtle">
		<Icon name="chevron_down" size={14} class="text-accent" />{bottom}
	</p>
	<p class="sr-only" aria-live="assertive" aria-atomic="true">{liveMessage}</p>
</div>

<style>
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
	.rank-row.lifted {
		z-index: 2;
		background: var(--color-surface-2, var(--color-surface));
		box-shadow:
			0 0 0 1px var(--color-accent),
			0 10px 24px -10px rgb(0 0 0 / 0.7);
		border-radius: 0.375rem;
	}
	.rank-row.lifted .drag-handle {
		color: var(--color-accent);
	}
	.rank-row.drop-before::before,
	.rank-row.drop-after::after {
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
	.rank-row.drop-before::before {
		top: -2px;
	}
	.rank-row.drop-after::after {
		bottom: -2px;
	}
</style>
