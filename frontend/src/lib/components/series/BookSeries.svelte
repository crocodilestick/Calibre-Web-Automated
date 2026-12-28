<script lang="ts">
	// The book page's series: its books as spines, and the next one that was announced.
	import { invalidate } from '$app/navigation';
	import type { BookDetail, BookListItem, NewsOfSeries } from '$api';
	import SendSeries from '$lib/components/book/SendSeries.svelte';
	import Spine from '$lib/components/Spine.svelte';
	import NextBooks from './NextBooks.svelte';
	import NextSpine from './NextSpine.svelte';

	let { book, series, news, class: cls = '' }: { book: BookDetail; series: BookListItem[]; news: NewsOfSeries | null; class?: string } = $props();

	const next = $derived(news?.next ?? null);
	// Stays after "Not interested" on a series with one book, so that Undo is there.
	let touched = $state(false);
</script>

{#if series.length > 1 || (series.length && (next || touched))}
	<section class={cls} aria-labelledby="series-heading">
		<h2 id="series-heading" class="eyebrow mb-3">The {book.series?.name} series</h2>
		<ul class="flex flex-wrap items-end gap-1 px-2">
			{#each series as other (other.id)}
				<li>
					<span class:outline-2={other.id === book.id} class="flex rounded-t-[3px] outline-accent outline-offset-[3px]">
						<Spine book={other} scale={0.7} />
					</span>
				</li>
			{/each}
			{#if next}<li class="flex"><NextSpine book={next} scale={0.7} target="next-in-series" /></li>{/if}
		</ul>
		<div class="plank"></div>
		{#if news}
			<div id="next-in-series" class="mt-5 empty:hidden">
				<NextBooks
					items={next ? [next] : []}
					alone
					waiting={news.waiting}
					label="Next in this series"
					onchanged={() => {
						touched = true;
						return invalidate('app:series-news');
					}}
				/>
			</div>
		{/if}
		{#if series.length > 1}<SendSeries books={series} name={book.series?.name ?? ''} />{/if}
	</section>
{/if}
