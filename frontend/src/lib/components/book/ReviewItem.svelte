<script lang="ts">
	// One review in the list. A long one shows its first lines.
	import type { Snippet } from 'svelte';
	import type { ReaderReview } from '$api';
	import Stars from '$lib/components/Stars.svelte';
	import { formatDate } from '$lib/format';

	let { review, picture, actions, note }: { review: ReaderReview; picture?: string; actions: Snippet; note?: Snippet } = $props();

	let open = $state(false);
	let long = $state(false);

	/** Whether the text is cut off at this width; also when a hidden tab is opened. */
	function measure(node: HTMLElement) {
		const watch = new ResizeObserver(() => {
			if (!open && node.clientHeight) long = node.scrollHeight > node.clientHeight + 1;
		});
		watch.observe(node);
		return { destroy: () => watch.disconnect() };
	}
</script>

<li class="flex gap-4 py-5">
	{#if picture}
		<img src={picture} alt="" class="size-9 shrink-0 rounded-full object-cover ring-1 ring-accent/40" />
	{:else}
		<span class="grid size-9 shrink-0 place-items-center rounded-full bg-surface-3 font-serif text-lg text-accent ring-1 ring-accent/40" aria-hidden="true" translate="no">{[...review.name][0]?.toUpperCase()}</span>
	{/if}
	<div class="min-w-0 flex-1">
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
			{#if review.mine}
				<span class="font-medium">You</span>
			{:else}
				<span class="min-w-0 font-medium [overflow-wrap:anywhere]" translate="no">{review.name}</span>
			{/if}
			{#if review.rating}<Stars rating={review.rating} size={14} />{/if}
			<span class="text-xs text-subtle">{formatDate(review.updated)}</span>
			<span class="-my-3 ml-auto text-sm">{@render actions()}</span>
		</div>
		{#if review.text}
			<p use:measure class="mt-1.5 font-text text-[1rem] leading-relaxed whitespace-pre-line text-fg/90 [overflow-wrap:anywhere] {open ? '' : 'line-clamp-3'}">{review.text}</p>
		{/if}
		{#if long || note}
			<div class="mt-1 flex flex-wrap items-center gap-x-4 text-sm">
				{#if long}
					<button type="button" class="min-h-11 text-accent hover:underline" aria-expanded={open} onclick={() => (open = !open)}>{open ? 'Show less' : 'Read more'}</button>
				{/if}
				{@render note?.()}
			</div>
		{/if}
	</div>
</li>
