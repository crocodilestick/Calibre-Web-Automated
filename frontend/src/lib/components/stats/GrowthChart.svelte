<script lang="ts">
	import { PAL } from '$lib/stats/palette';
	import { cumulative, longDate, shortDate } from '$lib/stats/shape';

	// Library size as an area on top, daily arrivals as columns below, sharing the x axis.
	let { days, added, total }: { days: string[]; added: number[]; total: number } = $props();
	let w = $state(0);
	const H = 230;
	const cum = $derived(cumulative(total, added));
	const n = $derived(cum.length);
	const x = (i: number) => 36 + (n > 1 ? (i / (n - 1)) * (w - 44) : (w - 44) / 2);
	const lo = $derived(Math.max(0, Math.min(...cum) - Math.max(2, Math.round((cum[n - 1] - cum[0]) * 0.1))));
	const hi = $derived(Math.max(...cum) + 1);
	const top = H * 0.62;
	const y = (v: number) => top - ((v - lo) / Math.max(1, hi - lo)) * (top - 10);
	const gm = $derived(Math.max(1, ...added));
	const bh = H - top - 26;
	const pts = $derived(cum.map((v, i) => `${x(i)},${y(v)}`).join(' '));
	const ticks = $derived(n > 1 ? [...new Set([0, Math.round((n - 1) / 3), Math.round(((n - 1) * 2) / 3), n - 1])] : [0]);
	const bw = $derived(Math.max(1.5, Math.min(6, ((w - 44) / Math.max(1, n)) * 0.7)));
</script>

<div class="relative" style:height="{H}px" bind:clientWidth={w} role="img" aria-label="Library size from {cum[0]} to {cum[n - 1]} books; {added.reduce((a, b) => a + b, 0)} added">
	{#if w && n}
		<svg class="absolute inset-0 h-full w-full overflow-visible" aria-hidden="true">
			{#each [...new Set([cum[0], cum[n - 1]])] as v (v)}
				<line x1="36" x2={w} y1={y(v)} y2={y(v)} stroke="var(--color-line)" />
				<text x="0" y={y(v) + 4} font-size="11.5" fill="var(--color-subtle)">{v.toLocaleString()}</text>
			{/each}
			<polygon points="{x(0)},{top} {pts} {x(n - 1)},{top}" fill={PAL.brass} fill-opacity="0.2" />
			<polyline points={pts} fill="none" stroke={PAL.brass} stroke-width="2" />
			{#each added as a, i (i)}
				{#if a}<rect x={x(i) - bw / 2} y={H - 20 - (a / gm) * bh} width={bw} height={(a / gm) * bh} rx="1.5" fill={PAL.verdigris} />{/if}
				<rect x={x(i) - (w - 44) / n / 2} y="0" width={(w - 44) / n} height={H - 20} fill="transparent" data-tip="{longDate(days[i])}\n{a} added · {cum[i].toLocaleString()} books" />
			{/each}
			<line x1="36" x2={w} y1={H - 20} y2={H - 20} stroke="var(--color-line)" />
			<text x="0" y={H - 24} font-size="11.5" fill="var(--color-subtle)">{gm}/day</text>
			{#each ticks as i (i)}
				<text x={x(i)} y={H - 4} text-anchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'} font-size="11.5" fill="var(--color-subtle)">{shortDate(days[i])}</text>
			{/each}
		</svg>
	{/if}
</div>
