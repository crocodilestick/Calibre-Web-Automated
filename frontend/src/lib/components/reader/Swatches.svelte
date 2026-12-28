<script lang="ts">
	// The highlighter's colours as a row of buttons.
	import { COLOR_NAMES, HIGHLIGHT_COLORS, type HighlightColor } from '$lib/reader/highlights';

	let { current = null, onpick, disabled = false, large = false }: { current?: HighlightColor | null; onpick: (color: HighlightColor) => void; disabled?: boolean; large?: boolean } = $props();
</script>

{#each COLOR_NAMES as name (name)}
	<button
		type="button"
		class="swatch"
		class:large
		style="--ink:{HIGHLIGHT_COLORS[name].ink}"
		aria-label={HIGHLIGHT_COLORS[name].label}
		title={HIGHLIGHT_COLORS[name].label}
		aria-pressed={current === null ? undefined : current === name}
		{disabled}
		onclick={() => onpick(name)}
	></button>
{/each}

<style>
	/* A 40px target around a 24px dot. */
	.swatch {
		width: 2.5rem;
		height: 2.5rem;
		flex: none;
		display: grid;
		place-items: center;
		border-radius: 999px;
	}
	.swatch::before {
		content: '';
		width: 1.5rem;
		height: 1.5rem;
		border-radius: 999px;
		background: var(--ink);
		transition: transform 0.12s;
	}
	.swatch.large {
		width: 3.25rem;
		height: 3.25rem;
	}
	.swatch.large::before {
		width: 2.125rem;
		height: 2.125rem;
	}
	.swatch:hover:not(:disabled)::before {
		transform: scale(1.12);
	}
	.swatch[aria-pressed='true']::before {
		box-shadow: 0 0 0 2px var(--cwa-surface), 0 0 0 4px var(--cwa-fg);
	}
	.swatch:focus-visible {
		outline: 2px solid var(--cwa-accent);
		outline-offset: -2px;
	}
	.swatch:disabled {
		opacity: 0.5;
	}
	@media (prefers-reduced-motion: reduce) {
		.swatch::before {
			transition: none;
		}
	}
</style>
