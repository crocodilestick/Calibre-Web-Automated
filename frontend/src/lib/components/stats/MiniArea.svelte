<script lang="ts">
	import { longDate } from '$lib/stats/shape';
	import { inSentence } from '$lib/i18n';

	// One small multiple: an area per day, a dashed line at the average, a dot on the latest day.
	let { values, days, color, label }: { values: number[]; days: string[]; color: string; label: string } = $props();
	let w = $state(0);
	const H = 70;
	const n = $derived(values.length);
	const m = $derived(Math.max(1, ...values));
	const x = (i: number) => (n > 1 ? (i / (n - 1)) * w : w / 2);
	const y = (v: number) => H - 4 - (v / m) * (H - 10);
	const avg = $derived(n ? values.reduce((a, b) => a + b, 0) / n : 0);
	const pts = $derived(values.map((v, i) => `${x(i)},${y(v)}`).join(' '));
</script>

<div class="relative h-[70px]" bind:clientWidth={w} role="img" aria-label="{label} per day, average {avg.toFixed(1)}">
	{#if w && n}
		<svg class="absolute inset-0 h-full w-full overflow-visible" aria-hidden="true">
			<polygon points="0,{H} {pts} {w},{H}" fill={color} fill-opacity="0.22" />
			<polyline points={pts} fill="none" stroke={color} stroke-width="2" stroke-linejoin="round" />
			<line x1="0" x2={w} y1={y(avg)} y2={y(avg)} stroke="var(--color-fg)" stroke-opacity="0.45" stroke-dasharray="3 3" />
			<circle cx={x(n - 1)} cy={y(values[n - 1])} r="3.5" fill={color} />
			{#each values as v, i (i)}
				<rect x={x(i) - w / n / 2} y="0" width={w / n} height={H} fill="transparent" data-tip="{longDate(days[i])}\n{v} {inSentence(label)}" />
			{/each}
		</svg>
	{/if}
</div>
