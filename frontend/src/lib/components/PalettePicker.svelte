<script lang="ts">
	// Top-bar palette switcher. The sun/moon beside it still flips night and daylight, and
	// every palette has both.
	import { PALETTES, theme } from '$lib/state/theme.svelte';
	import { choosePalette } from '$lib/state/palette-choice';

	let open = $state(false);
	let error = $state('');
	let root: HTMLElement | undefined = $state();

	async function pick(key: (typeof PALETTES)[number]['key']) {
		error = (await choosePalette(key)) ?? '';
		if (!error) open = false;
	}

	function onpointerdown(e: PointerEvent) {
		if (open && root && !root.contains(e.target as Node)) open = false;
	}
	function onkeydown(e: KeyboardEvent) {
		if (open && e.key === 'Escape') {
			open = false;
			root?.querySelector<HTMLButtonElement>('button')?.focus();
		}
	}
</script>

<svelte:window {onpointerdown} {onkeydown} />

<div class="relative" bind:this={root}>
	<button
		class="btn-ghost px-2.5"
		title="Colour palette"
		aria-haspopup="true"
		aria-expanded={open}
		onclick={() => (open = !open)}
	>
		<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
			<path d="M12 22a10 10 0 1 1 10-10c0 2.8-2.2 4-4 4h-1.8a1.7 1.7 0 0 0-1.2 2.9 1.7 1.7 0 0 1-1.2 2.9Z" />
			<circle cx="7.5" cy="10.5" r="1.2" fill="currentColor" />
			<circle cx="10.5" cy="6.8" r="1.2" fill="currentColor" />
			<circle cx="15" cy="7.2" r="1.2" fill="currentColor" />
		</svg>
		<span class="sr-only">Colour palette</span>
	</button>

	{#if open}
		<div class="absolute right-0 z-40 mt-2 w-60 rounded-card border border-line bg-surface p-2 shadow-card" role="radiogroup" aria-label="Colour palette">
			{#each PALETTES as p (p.key)}
				{@const on = theme.palette === p.key}
				<button
					type="button"
					role="radio"
					aria-checked={on}
					class="flex w-full items-center gap-3 rounded-[calc(var(--radius-card)-2px)] px-2 py-1.5 text-left text-sm hover:bg-surface-2 {on ? 'bg-surface-2' : ''}"
					onclick={() => pick(p.key)}
				>
					<!-- Night ground and daylight paper, split corner to corner. -->
					<span class="h-6 w-6 shrink-0 rounded-full border border-line" style="background:linear-gradient(135deg, {p.bg} 50%, {p.day.bg} 50%)" aria-hidden="true"></span>
					<span class="flex-1">{p.label}</span>
					{#if on}<span class="h-2 w-2 rounded-full bg-accent" aria-hidden="true"></span>{/if}
				</button>
			{/each}
			{#if error}<p class="px-2 pt-1 text-xs text-danger">{error}</p>{/if}
		</div>
	{/if}
</div>
