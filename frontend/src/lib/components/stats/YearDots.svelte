<script lang="ts">
	import { ERAS } from '$lib/stats/palette';
	import { eraOf } from '$lib/stats/shape';

	// One dot per book, stacked in a column per publication year, coloured by era.
	let { years }: { years: (readonly [number, number])[] } = $props();
	let w = $state(0);
	const first = $derived(years.length ? years[0][0] : 0);
	const last = $derived(years.length ? years[years.length - 1][0] : 0);
	const span = $derived(last - first + 1);
	const tall = $derived(Math.max(1, ...years.map(([, c]) => c)));
	const cw = $derived((w - 10) / Math.max(1, span));
	const r = $derived(Math.max(1.4, Math.min(3, cw / 2 - 0.5)));
	const step = $derived(r * 2 + 1);
	// Tall stacks would overflow: scale the column into the box when needed.
	const H = $derived(Math.max(150, Math.min(320, tall * step + 30)));
	const base = $derived(H - 22);
	const squeeze = $derived(Math.min(1, (base - r - 4) / Math.max(1, (tall - 1) * step)));
	const ticks = $derived.by(() => {
		const every = span > 150 ? 50 : span > 60 ? 20 : span > 25 ? 10 : 5;
		const out: number[] = [];
		for (let y = Math.ceil(first / every) * every; y <= last; y += every) out.push(y);
		return out;
	});
</script>

<div class="relative" style:height="{H}px" bind:clientWidth={w} role="img" aria-label="Books by publication year, {first} to {last}">
	{#if w && years.length}
		<svg class="absolute inset-0 h-full w-full overflow-visible" aria-hidden="true">
			<line x1="0" x2={w} y1={base} y2={base} stroke="var(--color-wood-lip)" />
			{#each ticks as t (t)}
				<text x={5 + (t - first) * cw + cw / 2} y={H - 4} text-anchor="middle" font-size="11.5" fill="var(--color-subtle)">{t}</text>
			{/each}
			{#each years as [y, c] (y)}
				{@const cx = 5 + (y - first) * cw + cw / 2}
				{#each { length: c } as _, k (k)}
					<circle {cx} cy={base - r - 1 - k * step * squeeze} {r} fill={ERAS[eraOf(y)].color} />
				{/each}
				<rect x={cx - Math.max(cw, 6) / 2} y="0" width={Math.max(cw, 6)} height={base} fill="transparent" data-tip="{y}\n{c} book{c === 1 ? '' : 's'}" />
			{/each}
		</svg>
	{/if}
</div>
