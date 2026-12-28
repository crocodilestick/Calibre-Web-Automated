<script lang="ts">
	// Shown beside words selected in the book: a colour highlights them, Note does that
	// and opens the note. Larger, on two rows, when they were selected with a finger.
	import Icon from '$lib/components/Icon.svelte';
	import type { HighlightColor, Selected } from '$lib/reader/highlights';
	import Swatches from './Swatches.svelte';

	let {
		selected,
		busy = false,
		onpick,
		onnote,
		oncopy
	}: { selected: Selected; busy?: boolean; onpick: (color: HighlightColor) => void; onnote: () => void; oncopy: () => void } = $props();

	const GAP = 10;
	const HANDLE = 26; // the selection handles hang this far below the words
	let width = $state(0);
	let height = $state(0);
	let area = $state<HTMLElement>();
	const place = $derived.by(() => {
		if (!area) return { x: 0, y: 0 };
		const a = area.getBoundingClientRect();
		const { left, right, top, bottom } = selected.box;
		const x = Math.min(Math.max((left + right) / 2 - a.left - width / 2, 8), Math.max(a.width - width - 8, 8));
		const above = top - a.top - height - GAP;
		const below = bottom - a.top + GAP + (selected.touch ? HANDLE : 0);
		const last = a.height - height - 8;
		// Above, else below, else over the end of a selection that fills the page.
		return { x, y: above >= 4 ? above : Math.min(below, last) };
	});
</script>

<div bind:this={area} class="pointer-events-none absolute inset-0 z-20">
	<div
		bind:offsetWidth={width}
		bind:offsetHeight={height}
		class="pointer-events-auto absolute flex w-max items-center border border-line bg-surface text-fg shadow-card {selected.touch
			? 'flex-col rounded-3xl p-1.5'
			: 'rounded-full px-1 py-0.5'}"
		style="left:{place.x}px;top:{place.y}px"
		role="toolbar"
		aria-label="Highlight"
	>
		<div class="flex"><Swatches {onpick} disabled={busy} large={selected.touch} /></div>
		{#if selected.touch}
			<div class="mt-1 flex w-full border-t border-line pt-1">
				<button type="button" class="action large" disabled={busy} onclick={onnote}><Icon name="pencil" size={18} /> Note</button>
				<button type="button" class="action large" onclick={oncopy}><Icon name="copy" size={18} /> Copy</button>
			</div>
		{:else}
			<span class="mx-1 h-6 w-px bg-line" aria-hidden="true"></span>
			<button type="button" class="action" disabled={busy} onclick={onnote}><Icon name="pencil" size={16} /> Note</button>
			<button type="button" class="action" onclick={oncopy}><Icon name="copy" size={16} /> Copy</button>
		{/if}
	</div>
</div>

<style>
	.action {
		display: flex;
		height: 2.5rem;
		align-items: center;
		justify-content: center;
		gap: 0.375rem;
		border-radius: 999px;
		padding: 0 0.75rem;
		font-size: 0.875rem;
	}
	.action.large {
		height: 3rem;
		flex: 1;
		gap: 0.5rem;
		font-size: 1rem;
	}
	.action:hover:not(:disabled) {
		background: var(--cwa-surface-2);
	}
	.action:disabled {
		opacity: 0.5;
	}
</style>
