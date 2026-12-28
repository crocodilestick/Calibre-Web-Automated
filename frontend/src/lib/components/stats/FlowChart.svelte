<script lang="ts">
	import { slot } from '$lib/stats/palette';

	// Import format → stored format, as ribbons from a column of sources into the targets.
	let { flows }: { flows: { from: string; to: string; value: number }[] } = $props();
	let w = $state(0);
	const H = 230;
	const total = $derived(flows.reduce((s, f) => s + f.value, 0));
	const targets = $derived([...new Set(flows.map((f) => f.to))]);
	const sources = $derived([...new Set(flows.map((f) => f.from))]);
	const color = (s: string) => slot(sources.indexOf(s) + 1); // slot 1 (brass) is the target
	const layout = $derived.by(() => {
		const lx = 78, rx = w - 56, gap = 3;
		const minH = 13;
		const free = H - 4 - gap * (flows.length - 1);
		const extra = Math.max(0, free - minH * flows.length);
		let y0 = 2;
		const tTop: Record<string, number> = {};
		let ty = 2;
		for (const t of targets) {
			tTop[t] = ty;
			ty += (flows.filter((f) => f.to === t).reduce((s, f) => s + f.value, 0) / total) * (H - 4 - 4 * (targets.length - 1)) + 4;
		}
		return {
			lx, rx,
			ribbons: flows.map((f) => {
				const h = minH + (f.value / total) * extra;
				const th = (f.value / total) * (H - 4 - 4 * (targets.length - 1));
				const t0 = tTop[f.to];
				tTop[f.to] += th;
				const mx = (lx + rx) / 2;
				const r = { f, y0, h, d: `M${lx},${y0}C${mx},${y0} ${mx},${t0} ${rx},${t0}L${rx},${t0 + th}C${mx},${t0 + th} ${mx},${y0 + h} ${lx},${y0 + h}Z` };
				y0 += h + gap;
				return r;
			})
		};
	});
	const tBox = $derived.by(() => {
		let y = 2;
		return targets.map((t) => {
			const size = flows.filter((f) => f.to === t).reduce((s, f) => s + f.value, 0);
			const h = (size / total) * (H - 4 - 4 * (targets.length - 1));
			const r = { t, size, y, h };
			y += h + 4;
			return r;
		});
	});
</script>

<div class="relative" style:height="{H}px" bind:clientWidth={w} role="img" aria-label="Imports by format: {flows.map((f) => `${f.from} to ${f.to} ${f.value}`).join(', ')}">
	{#if w && total}
		<svg class="absolute inset-0 h-full w-full overflow-visible" aria-hidden="true">
			{#each layout.ribbons as r (r.f.from + r.f.to)}
				<path d={r.d} fill={color(r.f.from)} fill-opacity="0.45" data-tip="{r.f.from} → {r.f.to}\n{r.f.value}" />
				<rect x={layout.lx - 6} y={r.y0} width="6" height={r.h} fill={color(r.f.from)} />
				<text x={layout.lx - 12} y={r.y0 + r.h / 2 + 4} text-anchor="end" font-size="12" fill="var(--color-fg)">{r.f.from} <tspan fill="var(--color-muted)">{r.f.value}</tspan></text>
			{/each}
			{#each tBox as b (b.t)}
				<rect x={layout.rx} y={b.y} width="8" height={b.h} fill="#c7922e" />
				<text x={layout.rx + 14} y={b.y + b.h / 2} font-size="13" fill="var(--color-fg)">{b.t}</text>
				<text x={layout.rx + 14} y={b.y + b.h / 2 + 16} font-size="12" fill="var(--color-muted)">{b.size}</text>
			{/each}
		</svg>
	{:else if !total}
		<p class="st-empty">No conversions recorded.</p>
	{/if}
</div>
