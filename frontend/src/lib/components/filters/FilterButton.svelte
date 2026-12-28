<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import { filterChips, type Filters } from '$lib/filters';
	import { session } from '$lib/state/session.svelte';
	import { PANEL_ID, panel } from './panel.svelte';

	let { filters }: { filters: Filters } = $props();
	const count = $derived(filterChips(filters, session.user?.custom_columns, session.shelves).length);
</script>

<button
	type="button"
	class="{count || panel.open ? 'btn-brass' : 'btn-outline'} min-h-9 rounded-xl px-3 py-1.5"
	aria-expanded={panel.open}
	aria-controls={PANEL_ID}
	aria-label={count ? `Filter, ${count} active` : 'Filter'}
	onclick={() => (panel.open = !panel.open)}
>
	<Icon name="sliders" size={16} />Filter
	{#if count}<span class="-mr-0.5 grid h-5 min-w-5 place-items-center rounded-full bg-accent px-1 text-xs font-bold text-accent-fg tabular-nums">{count}</span>{/if}
</button>
