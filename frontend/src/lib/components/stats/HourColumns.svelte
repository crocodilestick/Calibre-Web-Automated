<script lang="ts">
	import { clockHour } from '$lib/stats/shape';

	// Requests per hour of day, stacked by client (or one colour when there is no split).
	type Part = { label: string; color: string; counts: number[] };
	let { parts }: { parts: Part[] } = $props();
	const totals = $derived(Array.from({ length: 24 }, (_, h) => parts.reduce((s, p) => s + (p.counts[h] ?? 0), 0)));
	const m = $derived(Math.max(1, ...totals));
</script>

<div class="cols" role="img" aria-label="Requests by hour; busiest at {clockHour(totals.indexOf(Math.max(...totals)))}">
	{#each totals as v, h (h)}
		<div style:height="{(v / m) * 100}%" data-tip="{clockHour(h)}: {v}\n{parts.filter((p) => p.counts[h]).map((p) => `${p.label} ${p.counts[h]}`).join('\n')}">
			{#each parts as p (p.label)}{#if p.counts[h]}<i style:flex={p.counts[h]} style:background={p.color}></i>{/if}{/each}
		</div>
	{/each}
</div>
<div class="st-axis"><span>0:00</span><span>6:00</span><span>12:00</span><span>18:00</span><span>23:00</span></div>

<style>
	.cols {
		display: flex;
		align-items: end;
		gap: 3px;
		height: 200px;
	}
	.cols > div {
		flex: 1;
		display: flex;
		flex-direction: column-reverse;
		gap: 1.5px;
		min-height: 1px;
	}
	.cols i {
		border-radius: 1px;
		min-height: 1px;
	}
	.cols > div > i:last-child {
		border-radius: 3px 3px 1px 1px;
	}
</style>
