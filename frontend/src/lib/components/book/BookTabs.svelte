<script lang="ts">
	// About, Reviews and Highlights as tabs. A book without reviews and highlights has no tabs,
	// only a line to rate it under everything else.
	import type { Snippet } from 'svelte';
	import type { Highlight, ReaderReviews } from '$api';
	import { bookTabs, tabForKey, type BookTab } from '$lib/book/tabs';
	import { session } from '$lib/state/session.svelte';
	import Highlights from './Highlights.svelte';
	import Reviews from './Reviews.svelte';

	let {
		bookId,
		highlights,
		reviews = $bindable(),
		tab = $bindable(),
		wide = false,
		about
	}: {
		bookId: number;
		highlights: Highlight[];
		reviews: ReaderReviews;
		tab: BookTab;
		wide?: boolean;
		about: Snippet;
	} = $props();

	const LABEL: Record<BookTab, string> = { about: 'About', reviews: 'Reviews', highlights: 'Highlights' };
	const tabs = $derived(bookTabs(reviews, highlights.length));
	const count = $derived<Record<BookTab, number>>({ about: 0, reviews: reviews.items.length, highlights: highlights.length });
	const shown = $derived(tabs.includes(tab) ? tab : 'about');
	let bar = $state<HTMLElement>();

	function onkeydown(e: KeyboardEvent) {
		const next = tabForKey(tabs, shown, e.key);
		if (!next) return;
		e.preventDefault();
		tab = next;
		bar?.querySelector<HTMLElement>(`#tab-${next}`)?.focus();
	}
</script>

{#if tabs.length}
	<div bind:this={bar} id="book-tabs" class="mb-6 flex scroll-mt-24 overflow-x-auto border-b border-line {wide ? 'mt-10' : 'md:mt-8'}" role="tablist" aria-label="About this book" tabindex="-1" {onkeydown}>
		{#each tabs as id (id)}
			<button
				type="button"
				role="tab"
				id="tab-{id}"
				aria-selected={shown === id}
				aria-controls="panel-{id}"
				tabindex={shown === id ? 0 : -1}
				class="min-h-11 shrink-0 border-b-2 px-3 font-serif text-xl transition-colors sm:px-4 {shown === id ? 'border-accent text-fg' : 'border-transparent text-muted hover:text-fg'}"
				onclick={() => (tab = id)}>{LABEL[id]}{#if count[id]}<span class="ml-1.5 font-sans text-xs text-subtle">{count[id]}</span>{/if}</button
			>
		{/each}
	</div>
	<!-- All of them stay in the page, so a half-written review survives a look at another tab. -->
	<div id="panel-about" role="tabpanel" aria-labelledby="tab-about" hidden={shown !== 'about'}>{@render about()}</div>
	<div id="panel-reviews" role="tabpanel" aria-labelledby="tab-reviews" hidden={shown !== 'reviews'}><Reviews {bookId} bind:reviews /></div>
	{#if highlights.length}
		<div id="panel-highlights" role="tabpanel" aria-labelledby="tab-highlights" hidden={shown !== 'highlights'}><Highlights {bookId} items={highlights} {wide} /></div>
	{/if}
{:else}
	{#if wide}<div class="my-10 h-px w-24 bg-accent/60"></div>{/if}
	<div class={wide ? '' : 'md:mt-8'}>{@render about()}</div>
	{#if session.loggedIn}
		<section class={wide ? 'mt-14' : 'mt-10'} aria-label="Reviews">
			<Reviews
				{bookId}
				bind:reviews={
					() => reviews,
					(now) => {
						if (bookTabs(now, 0).length) tab = 'reviews'; // it moves there
						reviews = now;
					}
				}
			/>
		</section>
	{/if}
{/if}
