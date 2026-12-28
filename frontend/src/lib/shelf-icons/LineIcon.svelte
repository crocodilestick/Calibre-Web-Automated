<script lang="ts">
	import type { LineIcon } from './line-icons';

	// A Night Shelf line icon: Lucide outlines over a soft duotone fill, drawn in the
	// tint's colour (a --cwa-tint-* variable, so daylight gets its darker shade) or the text colour.
	let {
		icon,
		tint = null,
		size = 20,
		class: className = ''
	}: { icon: LineIcon; tint?: string | null; size?: number; class?: string } = $props();
</script>

<svg
	xmlns="http://www.w3.org/2000/svg"
	width={size}
	height={size}
	viewBox="0 0 24 24"
	fill="none"
	stroke="currentColor"
	stroke-width={size <= 16 ? 2 : 1.6}
	stroke-linecap="round"
	stroke-linejoin="round"
	class="line-icon shrink-0 {className}"
	style:color={tint ? `var(--cwa-tint-${tint})` : null}
	aria-hidden="true"
>
	<!-- Static markup generated from lucide-static (scripts/build-shelf-icons.mjs). -->
	{@html icon.svg}
</svg>

<style>
	.line-icon :global(.d) {
		fill: currentColor;
		fill-opacity: 0.2;
		stroke: none;
	}
</style>
