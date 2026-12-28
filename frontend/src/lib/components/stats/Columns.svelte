<script lang="ts">
	// Plain columns with a label under each and the value on top; dashed average line.
	type Col = { label: string; value: number; tip?: string };
	let { cols, color, height = 150, showValues = true, average = true }: { cols: Col[]; color: string; height?: number; showValues?: boolean; average?: boolean } = $props();
	const m = $derived(Math.max(1, ...cols.map((c) => c.value)));
	const avg = $derived(cols.length ? cols.reduce((s, c) => s + c.value, 0) / cols.length : 0);
	const plot = $derived(height - 34);
	// Labels and numbers need room: with many columns only every nth gets one, counted from the newest.
	const every = $derived(Math.ceil(cols.length / 8));
	const shown = (i: number) => (cols.length - 1 - i) % every === 0;
</script>

<div class="wrap" style:height="{height}px" role="img" aria-label={cols.map((c) => `${c.label} ${c.value}`).join(', ')}>
	<div class="plot" style:height="{plot}px">
		{#each cols as c, i (i)}
			<div class="col" data-tip={c.tip ?? `${c.label}\n${c.value}`}>
				{#if showValues && cols.length <= 16}<span class="val">{c.value}</span>{/if}
				<i style:height="{(c.value / m) * 100}%" style:background={color}></i>
			</div>
		{/each}
		{#if average && cols.length > 1}<u style:bottom="{(avg / m) * 100}%"></u>{/if}
	</div>
	<div class="labels">
		{#each cols as c, i (i)}<span>{shown(i) ? c.label : ''}</span>{/each}
	</div>
</div>

<style>
	.wrap {
		display: flex;
		flex-direction: column;
		justify-content: end;
	}
	.plot {
		position: relative;
		display: flex;
		align-items: end;
		gap: 6px;
	}
	.col {
		flex: 1;
		height: 100%;
		display: flex;
		flex-direction: column;
		justify-content: end;
		align-items: center;
	}
	.col i {
		width: 64%;
		min-height: 1px;
		border-radius: 3px 3px 0 0;
	}
	.val {
		font-size: 11.5px;
		margin-bottom: 2px;
	}
	u {
		position: absolute;
		left: 0;
		right: 0;
		border-top: 1px dashed color-mix(in srgb, var(--color-fg) 50%, transparent);
		text-decoration: none;
		pointer-events: none;
	}
	.labels {
		display: flex;
		gap: 6px;
		margin-top: 4px;
	}
	.labels span {
		flex: 1;
		text-align: center;
		font-size: 11px;
		color: var(--color-subtle);
		white-space: nowrap;
		min-width: 0;
		display: flex;
		justify-content: center;
	}
</style>
