<script lang="ts">
	// Small pictures of a PDF's pages, drawn one at a time as they scroll into sight.
	import { onMount } from 'svelte';
	import type { PdfView } from '$lib/reader/pdf';

	let { view, pages, current, onpick }: { view: PdfView; pages: number; current: number; onpick: (page: number) => void } = $props();

	let pictures = $state<Record<number, string>>({});
	let list = $state<HTMLElement>();
	const wanted = new Set<number>();
	const failed = new Set<number>();
	let drawing = false;
	let stopped = false;

	async function draw() {
		if (drawing) return;
		drawing = true;
		for (let n; !stopped && (n = wanted.values().next().value) !== undefined; ) {
			wanted.delete(n);
			if (pictures[n] || failed.has(n)) continue;
			const url = await view.thumbnail(n, 260).catch(() => null);
			if (stopped) {
				if (url) URL.revokeObjectURL(url);
			} else if (url) pictures[n] = url;
			else failed.add(n);
		}
		drawing = false;
	}

	onMount(() => {
		list?.querySelector('[aria-current]')?.scrollIntoView({ block: 'center' });
		const seen = new IntersectionObserver(
			(entries) => {
				for (const e of entries) {
					const n = Number((e.target as HTMLElement).dataset.page);
					if (e.isIntersecting) wanted.add(n);
					else wanted.delete(n); // scrolled past before its turn
				}
				draw();
			},
			{ rootMargin: '200px' }
		);
		for (const el of list?.children ?? []) seen.observe(el);
		return () => {
			stopped = true;
			seen.disconnect();
			for (const url of Object.values(pictures)) URL.revokeObjectURL(url);
		};
	});
</script>

<div class="grid grid-cols-2 gap-3 p-2" bind:this={list}>
	{#each { length: pages } as _, i (i)}
		{@const n = i + 1}
		<button type="button" data-page={n} class="group flex flex-col items-center gap-1 text-xs text-muted tabular-nums" aria-label="Page {n}" aria-current={n === current ? 'page' : undefined} onclick={() => onpick(n)}>
			<span class="sheet grid aspect-[3/4] w-full place-items-center overflow-hidden rounded-sm bg-surface-2 group-hover:ring-2 group-hover:ring-accent/60" class:here={n === current}>
				{#if pictures[n]}<img src={pictures[n]} alt="" class="max-h-full max-w-full" />{/if}
			</span>
			{n}
		</button>
	{/each}
</div>

<style>
	.here {
		outline: 2px solid var(--cwa-accent);
		outline-offset: 2px;
	}
</style>
