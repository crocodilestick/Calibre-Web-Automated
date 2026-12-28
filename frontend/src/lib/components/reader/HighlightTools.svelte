<script lang="ts">
	// Over the page: the menu beside selected words, a tapped highlight's card, Undo after a
	// delete, and the line that says what happened.
	import type { Highlighter } from '$lib/reader/highlighter.svelte';
	import MarkCard from './MarkCard.svelte';
	import SelectionMenu from './SelectionMenu.svelte';

	let { tools, covered = false }: { tools: Highlighter; /** A panel is open over the page. */ covered?: boolean } = $props();
</script>

{#if tools.selected && !covered}
	<SelectionMenu selected={tools.selected} busy={tools.busy} onpick={(c) => tools.highlight(c)} onnote={() => tools.highlight(undefined, true)} oncopy={() => tools.copy()} />
{:else if tools.shown}
	{#key tools.shown.id ?? tools.shown}
		<MarkCard
			mark={tools.shown}
			writing={tools.writing}
			onTop={tools.cardOnTop}
			busy={tools.busy}
			oncolor={(c) => tools.recolor(c)}
			onnote={(text) => tools.saveNote(text)}
			ondelete={() => tools.remove()}
			onclose={() => (tools.shown = null)}
		/>
	{/key}
{:else if tools.deleted}
	<div class="absolute bottom-3 left-1/2 z-20 flex -translate-x-1/2 items-center gap-1 rounded-full border border-line bg-surface py-1 pr-1 pl-4 text-sm whitespace-nowrap text-fg shadow-card" role="status">
		Highlight deleted
		<button type="button" class="btn-ghost px-3 text-accent" disabled={tools.busy} onclick={() => tools.undo()}>Undo</button>
	</div>
{/if}

{#if tools.said}
	<div class="note pointer-events-none absolute top-3 left-1/2 z-20 -translate-x-1/2 rounded-full border border-line bg-surface px-4 py-1.5 text-xs text-fg shadow-card" role="status">
		{tools.said}
	</div>
{/if}
