<script lang="ts">
	// Orrery's lollipops: a dotted track, a stem and a dot per row.
	type Item = { label: string; value: number; color?: string; tip?: string; labelClass?: string };
	let { items, labelWidth = '5em' }: { items: Item[]; labelWidth?: string } = $props();
	const m = $derived(Math.max(1, ...items.map((i) => i.value)));
</script>

<div class="rows">
	{#each items as it, i (i)}
		<div class="lol" style:grid-template-columns="minmax(0, {labelWidth}) minmax(0, 1fr) 3em" data-tip={it.tip ?? `${it.label}\n${it.value}`}>
			<span class="truncate {it.labelClass ?? ''}">{it.label}</span>
			<div class="t"><i style:--c={it.color ?? '#c7922e'} style:width="calc({(it.value / m) * 100}% - 6px)"></i></div>
			<span class="v">{it.value.toLocaleString()}</span>
		</div>
	{/each}
</div>

<style>
	.rows {
		display: grid;
		gap: 8px;
	}
	.lol {
		display: grid;
		gap: 10px;
		align-items: center;
		font-size: 13.5px;
	}
	.t {
		position: relative;
		height: 14px;
	}
	.t::before {
		content: '';
		position: absolute;
		left: 0;
		right: 0;
		top: 6.5px;
		border-top: 1px dotted var(--color-line);
	}
	.t i {
		position: absolute;
		left: 0;
		top: 6px;
		height: 2px;
		min-width: 0;
		background: var(--c);
	}
	.t i::after {
		content: '';
		position: absolute;
		right: -6px;
		top: -5px;
		width: 12px;
		height: 12px;
		border-radius: 50%;
		background: var(--c);
		box-shadow: 0 0 0 2px var(--color-surface);
	}
	.v {
		text-align: right;
		color: var(--color-muted);
		font-variant-numeric: tabular-nums;
	}
</style>
