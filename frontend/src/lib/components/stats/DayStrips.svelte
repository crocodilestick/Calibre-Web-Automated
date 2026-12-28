<script lang="ts">
	import { bucketDays, shortDate } from '$lib/stats/shape';

	// Stacks' "day by day" strips: a row of squares per service, brighter when busier.
	type Stream = { label: string; color: string; counts: number[]; total: number; href?: string };
	let { days, streams }: { days: string[]; streams: Stream[] } = $props();
	const cells = $derived(streams.map((s) => bucketDays(days, s.counts)));
	const cols = $derived(cells[0]?.length ?? 0);
</script>

<div class="streams">
	{#each streams as s, si (s.label)}
		{@const m = Math.max(1, ...cells[si].map((c) => c.value))}
		<div class="srow">
			<span class="flex items-center gap-2"><span class="sw" style:background={s.color}></span>{#if s.href}<a href={s.href} class="hover:text-accent">{s.label}</a>{:else}{s.label}{/if}</span>
			<div class="cells" style:grid-template-columns="repeat({cols}, minmax(0, 1fr))" role="img" aria-label="{s.label}: {s.total} in this range">
				{#each cells[si] as c (c.day)}
					<i style:background={c.value ? s.color : 'var(--stat-ground)'} style:opacity={c.value ? 0.35 + (0.65 * c.value) / m : 1} data-tip="{s.label} · {c.label}\n{c.value}"></i>
				{/each}
			</div>
			<span class="st-num text-right">{s.total.toLocaleString()}</span>
		</div>
	{/each}
	{#if days.length}
		<div class="srow">
			<span></span>
			<div class="st-axis cells-x"><span>{shortDate(days[0])}</span><span>{shortDate(days[days.length - 1])}</span></div>
			<span></span>
		</div>
	{/if}
</div>

<style>
	.streams {
		display: grid;
		gap: 10px;
	}
	.srow {
		display: grid;
		grid-template-columns: 120px minmax(0, 1fr) 54px;
		gap: 12px;
		align-items: center;
		font-size: 14px;
	}
	.sw {
		width: 10px;
		height: 14px;
		border-radius: 2px;
		flex: none;
	}
	.cells {
		display: grid;
		gap: 2px;
	}
	.cells i {
		aspect-ratio: 1;
		border-radius: 2px;
		max-height: 22px;
	}
	@container (max-width: 520px) {
		.srow {
			grid-template-columns: minmax(0, 1fr) 40px;
			row-gap: 6px;
		}
		.srow .cells,
		.srow .cells-x {
			grid-column: 1 / -1;
			grid-row: 2;
		}
	}
</style>
