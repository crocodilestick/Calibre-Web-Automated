<script lang="ts">
	let { values, color, height = 24 }: { values: number[]; color: string; height?: number } = $props();
	const m = $derived(Math.max(1, ...values));
	const pts = $derived(
		values.length > 1 ? values.map((v, i) => `${(i / (values.length - 1)) * 100},${height - 2 - (v / m) * (height - 4)}`).join(' ') : ''
	);
</script>

<svg viewBox="0 0 100 {height}" preserveAspectRatio="none" style:height="{height}px" class="block w-full" aria-hidden="true">
	{#if pts}<polyline fill="none" stroke={color} stroke-width="1.6" vector-effect="non-scaling-stroke" points={pts} />{/if}
</svg>
