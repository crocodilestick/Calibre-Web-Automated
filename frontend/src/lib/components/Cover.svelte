<script lang="ts">
	import { colorsFor } from '$lib/spines';

	let {
		src,
		srcset = null,
		alt,
		title = '',
		author = '',
		seed = 0,
		eager = false,
		oversample = 1,
		class: className = ''
	}: {
		src: string | null;
		srcset?: string | null;
		alt: string;
		title?: string;
		author?: string;
		seed?: number | string;
		eager?: boolean;
		/** Ask for this many times more pixels: a rotated cover is resampled, and a larger source keeps it crisp. */
		oversample?: number;
		class?: string;
	} = $props();

	// The address that failed, not a yes or no: the same component shows the next book, or a new cover.
	let failedSrc = $state<string | null>(null);
	const failed = $derived(failedSrc === src);
	const colors = $derived(colorsFor(seed, title));

	// srcset uses width descriptors, so the browser needs the rendered width to pick a
	// thumbnail. Covers change size with the grid and the page layout, so measure instead
	// of guessing; the image waits for the first measurement (same frame) so it never
	// fetches a candidate chosen for the wrong size.
	let width = $state(0);
	const sizes = $derived(width ? `${Math.ceil(width * oversample)}px` : undefined);
</script>

<!-- A book standing face-out: real cover art, or a cloth binding with the title when there is none. -->
<div class="cover relative aspect-[2/3] overflow-hidden rounded-[2px_6px_6px_2px] {className}" bind:clientWidth={width}>
	{#if src && !failed}
		{#if !srcset || width}
		<img
			{src}
			srcset={srcset ?? undefined}
			{sizes}
			{alt}
			loading={eager ? 'eager' : 'lazy'}
			decoding="async"
			onerror={() => (failedSrc = src)}
			class="h-full w-full object-cover"
		/>
		{/if}
	{:else}
		<div
			class="flex h-full w-full flex-col justify-between py-[8%] pr-[8%] pl-[12%]"
			style="background:{colors[0]};color:{colors[1]}"
			role="img"
			aria-label={alt}
		>
			<span class="font-serif text-[clamp(0.9rem,2.2cqw+0.6rem,2rem)] leading-[0.95] wrap-anywhere" aria-hidden="true">{title}</span>
			<span class="truncate text-[0.6rem] tracking-[0.12em] uppercase opacity-80" aria-hidden="true">{author}</span>
		</div>
	{/if}
	<span class="pointer-events-none absolute inset-y-0 left-0 w-[5%] bg-black/20" aria-hidden="true"></span>
</div>

<style>
	.cover {
		container-type: inline-size;
		box-shadow:
			0 0 0 1px var(--color-edge),
			0 10px 18px var(--cwa-book-shadow);
	}
</style>
