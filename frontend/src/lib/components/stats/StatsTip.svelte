<script lang="ts">
	// One tooltip for the whole page: any element with data-tip shows it on hover.
	// The text is plain (lines split on \n, the first one bold), never HTML, since titles
	// and search terms come from users.
	let lines = $state<string[]>([]);
	let x = $state(0);
	let y = $state(0);
	let el = $state<HTMLDivElement>();

	function move(e: PointerEvent) {
		const t = (e.target as Element | null)?.closest?.('[data-tip]');
		const text = t?.getAttribute('data-tip');
		if (!text) {
			lines = [];
			return;
		}
		lines = text.split(/\\n|\n/);
		const w = el?.offsetWidth ?? 200;
		const h = el?.offsetHeight ?? 50;
		x = e.clientX + 14 + w > innerWidth - 8 ? e.clientX - w - 14 : e.clientX + 14;
		y = e.clientY + 14 + h > innerHeight - 8 ? e.clientY - h - 14 : e.clientY + 14;
	}
</script>

<svelte:document onpointermove={move} onpointerleave={() => (lines = [])} />

<div bind:this={el} class="tip" style:left="{x}px" style:top="{y}px" style:opacity={lines.length ? 1 : 0} aria-hidden="true">
	{#each lines as line, i (i)}
		{#if i === 0}<b>{line}</b>{:else}<br />{line}{/if}
	{/each}
</div>

<style>
	.tip {
		position: fixed;
		z-index: 60;
		pointer-events: none;
		max-width: 260px;
		padding: 8px 10px;
		border: 1px solid var(--color-line);
		border-radius: 8px;
		background: var(--color-sidebar);
		color: var(--color-fg);
		font-size: 13px;
		line-height: 1.4;
		box-shadow: 0 10px 24px rgb(0 0 0 / 0.5);
		transition: opacity 0.12s;
	}
	.tip b {
		font-weight: 500;
	}
</style>
