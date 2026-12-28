<script lang="ts">
	import { percents, waffleCells } from '$lib/stats/shape';

	type Item = { label: string; value: number; color: string };
	let { title, items }: { title: string; items: Item[] } = $props();
	const cells = $derived(waffleCells(items));
	const pct = $derived(percents(items.map((i) => i.value)));
</script>

<div>
	<h3 class="mb-2">{title}</h3>
	{#if cells.length}
		<div class="waf" role="img" aria-label="{title}: {items.map((it, i) => `${it.label} ${pct[i]}%`).join(', ')}">
			{#each cells as c, i (i)}<i style:background={c.color} data-tip="{c.label}\n{pct[items.indexOf(c)]}%"></i>{/each}
		</div>
		<div class="wl">
			{#each items as it, i (it.label)}
				<div><span class="st-chip" style:background={it.color}></span>{it.label}<em>{pct[i]}%</em></div>
			{/each}
		</div>
	{:else}
		<p class="st-sub">Nothing recorded.</p>
	{/if}
</div>

<style>
	.waf {
		display: grid;
		grid-template-columns: repeat(10, minmax(0, 1fr));
		gap: 2px;
		max-width: 170px;
	}
	.waf i {
		aspect-ratio: 1;
		border-radius: 2px;
	}
	.wl {
		display: grid;
		gap: 2px;
		margin-top: 8px;
		font-size: 12.5px;
	}
	.wl div {
		display: flex;
		align-items: center;
	}
	.wl em {
		margin-left: auto;
		font-style: normal;
		color: var(--color-muted);
	}
</style>
