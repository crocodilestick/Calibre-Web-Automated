<script lang="ts">
	// The Night Shelf frame shared by the logged-out pages: login, register, forgot password
	// and remote login. A headline on the left, a card on the right, a wall of books below.
	import type { Snippet } from 'svelte';
	import { SPINE_PALETTE } from '$lib/spines';

	let {
		eyebrow = 'Calibre‑Web Automated',
		heading,
		children,
		footer
	}: { eyebrow?: string; heading: Snippet; children: Snippet; footer?: Snippet } = $props();

	// Decoration only.
	const wall = Array.from({ length: 64 }, (_, i) => ({
		bg: SPINE_PALETTE[(i * 7) % SPINE_PALETTE.length][0],
		w: 22 + ((i * 13) % 16),
		h: 150 + ((i * 37) % 110),
		op: 0.3 + ((i * 7) % 10) / 22,
		lean: i === 17 || i === 41
	}));
</script>

<main class="flex min-h-dvh flex-col justify-between overflow-hidden">
	<div class="mx-auto flex w-full max-w-6xl flex-wrap items-center gap-x-16 gap-y-10 px-6 pt-16 pb-10 sm:px-10 lg:pt-28">
		<div class="flex min-w-[18rem] flex-[1_1_26rem] flex-col gap-4">
			<span class="eyebrow">{eyebrow}</span>
			<h1 class="font-serif text-6xl leading-[0.9] tracking-[-0.02em] sm:text-7xl lg:text-[6.5rem]">
				{@render heading()}
			</h1>
		</div>

		<div class="min-w-0 flex-[0_1_25rem]">
			<div class="rounded-2xl border border-line bg-surface p-7 shadow-[0_40px_80px_rgb(0_0_0/0.45)] sm:p-8">
				{@render children()}
			</div>
			{#if footer}
				<p class="mt-5 flex justify-between gap-4 px-1 text-sm">{@render footer()}</p>
			{/if}
		</div>
	</div>

	<div aria-hidden="true">
		<div class="flex h-64 items-end gap-[3px] px-6">
			{#each wall as b, i (i)}
				<span
					class="shrink-0 rounded-t-[3px] shadow-[inset_-5px_0_0_rgb(0_0_0/0.2)] ring-1 ring-edge"
					style="width:{b.w}px;height:{b.h}px;background:{b.bg};opacity:{b.op};transform-origin:bottom left;transform:rotate({b.lean ? -9 : 0}deg)"
				></span>
			{/each}
		</div>
		<div class="plank rounded-none"></div>
		<div class="h-10 bg-sidebar"></div>
	</div>
</main>
