<script lang="ts">
	// The country stores of one site (Amazon, Kobo): the added ones, and a list to add more from.
	import type { StoreSite } from '$lib/cwa-settings';

	let { site, stores, onadd, onremove }: { site: StoreSite; stores: string[]; onadd: (store: string) => void; onremove: (store: string) => void } = $props();

	const addable = $derived(Object.keys(site.stores).filter((s) => !stores.includes(s)));
	let picked = $state('');
	const toAdd = $derived(addable.includes(picked) ? picked : addable[0] ?? '');

	function add() {
		if (!toAdd) return;
		onadd(toAdd);
		picked = '';
	}
</script>

<div class="mt-4" role="group" aria-label="{site.name} stores">
	<p>{site.name} stores</p>
	<p class="mt-0.5 text-xs text-subtle">{site.hint}</p>
	{#if stores.length}
		<ul class="mt-2 flex flex-wrap gap-1.5">
			{#each stores as s (s)}
				<li class="chip gap-1 !pr-1">{site.stores[s]}
					<button type="button" class="rounded-full px-1 leading-none text-subtle hover:text-danger"
						aria-label="Remove {site.stores[s]}" title="Remove this store" onclick={() => onremove(s)}>×</button></li>
			{/each}
		</ul>
	{/if}
	{#if addable.length}
		<div class="mt-2 flex flex-wrap gap-2">
			<select class="input min-w-[8rem] flex-1" aria-label="{site.name} store to add" value={toAdd} onchange={(e) => (picked = e.currentTarget.value)}>
				{#each addable as s (s)}<option value={s}>{site.stores[s]}</option>{/each}
			</select>
			<button type="button" class="btn-outline grow" onclick={add}>Add as provider</button>
		</div>
	{/if}
</div>
