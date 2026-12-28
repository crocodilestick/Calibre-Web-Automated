<script lang="ts">
	import { heat } from '$lib/stats/palette';
	import { longDate, shortDate, weekdayMon } from '$lib/stats/shape';

	// Up to six weeks: a month calendar with the date in each cell. Longer ranges: one
	// column per week, a row per weekday, no numbers.
	let { days, totals }: { days: string[]; totals: number[] } = $props();
	const lo = $derived(Math.min(...totals));
	const hi = $derived(Math.max(...totals));
	const t = (v: number) => (hi > lo ? (v - lo) / (hi - lo) : v ? 1 : 0);
	const lead = $derived(days.length ? weekdayMon(days[0]) : 0);
	const compact = $derived(days.length > 42);
	const WD = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
</script>

{#if !compact}
	<div class="cal" role="img" aria-label="Events per day, calendar">
		{#each WD as d (d)}<span class="h">{d}</span>{/each}
		{#each { length: lead } as _, i (i)}<span></span>{/each}
		{#each days as d, i (d)}
			{@const k = t(totals[i])}
			<i style:background={heat(0.04 + k * 0.96)} style:color={k > 0.55 ? 'var(--stat-ink-lit)' : 'var(--stat-ink-dim)'} data-tip="{longDate(d)}\n{totals[i]} events">{Number(d.slice(8))}</i>
		{/each}
	</div>
{:else}
	<div class="weeks" style:grid-template-columns="repeat({Math.ceil((lead + days.length) / 7)}, minmax(0, 1fr))" role="img" aria-label="Events per day, by week">
		{#each { length: lead } as _, i (i)}<span></span>{/each}
		{#each days as d, i (d)}
			<i style:background={heat(0.04 + t(totals[i]) * 0.96)} data-tip="{longDate(d)}\n{totals[i]} events"></i>
		{/each}
	</div>
	<div class="st-axis"><span>{shortDate(days[0])}</span><span>{shortDate(days[days.length - 1])}</span></div>
{/if}

<style>
	.cal {
		display: grid;
		grid-template-columns: repeat(7, minmax(0, 1fr));
		gap: 4px;
	}
	.cal i {
		aspect-ratio: 2;
		border-radius: 5px;
		font-style: normal;
		font-size: 11.5px;
		padding: 3px 6px;
	}
	.cal .h {
		font-size: 12px;
		color: var(--color-subtle);
		padding: 0 2px;
	}
	.weeks {
		display: grid;
		grid-template-rows: repeat(7, auto);
		grid-auto-flow: column;
		gap: 2px;
	}
	.weeks i {
		aspect-ratio: 1;
		border-radius: 2px;
		max-height: 18px;
	}
</style>
