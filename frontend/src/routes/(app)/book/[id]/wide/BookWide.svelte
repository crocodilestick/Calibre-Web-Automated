<script lang="ts">
	// The book page on large screens (1700px+): the cover and shelf tools on the left, the
	// description down the middle, and the details sit in the right margin like a
	// book's marginalia. Read / download / send sit beside the author line, so nothing needs a scroll.
	import { base } from '$app/paths';
	import type { Highlight, ReaderReviews, ReadStatus } from '$api';
	import type { BookTab } from '$lib/book/tabs';
	import Cover from '$lib/components/Cover.svelte';
	import BookSeries from '$lib/components/series/BookSeries.svelte';
	import BookActions from '$lib/components/book/BookActions.svelte';
	import FetchedMetadata from '$lib/components/book/FetchedMetadata.svelte';
	import BookTabs from '$lib/components/book/BookTabs.svelte';
	import ReaderRating from '$lib/components/book/ReaderRating.svelte';
	import ReadButtons from '$lib/components/book/ReadButtons.svelte';
	import { formatYear, seriesIndex } from '$lib/format';
	import BookFacts from './BookFacts.svelte';
	import type { WideProps } from './types';

	let {
		book,
		series,
		news,
		readable,
		canRead,
		canDownload,
		highlights,
		openReviews,
		readStatus = $bindable(),
		archived = $bindable(),
		reviews = $bindable(),
		tab = $bindable()
	}: WideProps & {
		highlights: Highlight[];
		openReviews?: () => void;
		readStatus: ReadStatus;
		archived: boolean;
		reviews: ReaderReviews;
		tab: BookTab;
	} = $props();

	const STATUS_LABEL = { finished: 'Read', in_progress: 'Reading', unread: 'Unread' } as const;
</script>

<article class="mx-auto grid max-w-[120rem] grid-cols-[minmax(17rem,21rem)_minmax(0,1fr)_minmax(14rem,18rem)] gap-x-[clamp(3rem,3.5vw,5.5rem)] pt-4">
	<div class="self-start">
		<div class="-rotate-2 transition-transform hover:rotate-0" data-book-cover>
			<Cover src={book.cover_url} srcset={book.cover_srcset} alt="Cover of {book.title}" title={book.title} author={book.authors[0]?.name ?? ''} seed={book.id} eager oversample={1.5} class="shadow-[-20px_34px_60px_rgb(0_0_0/0.55)]" />
		</div>
		<div class="mt-4"><BookActions {book} bind:readStatus bind:archived /></div>
	</div>

	<div class="min-w-0 pb-24">
		{#if book.series}
			<a href="{base}/browse/series/{book.series.id}" class="eyebrow text-accent hover:underline">{book.series.name} · Book {seriesIndex(book.series_index)}</a>
		{/if}
		<h1 class="mt-4 font-serif text-[clamp(5rem,5vw,8rem)] wrap-anywhere leading-[0.88] tracking-[-0.02em]">{book.title}</h1>

		<div class="mt-6 flex flex-wrap items-center justify-between gap-x-8 gap-y-6">
			<div class="min-w-0">
				{#if book.authors.length}
					<p class="font-serif text-3xl text-muted italic">
						by {#each book.authors as author, i (author.id)}{i ? ', ' : ''}<a class="underline decoration-line underline-offset-[7px] hover:text-accent" href="{base}/browse/authors/{author.id}">{author.name}</a>{/each}
					</p>
				{/if}
				<div class="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-subtle">
					<ReaderRating rating={book.rating} {reviews} onopen={openReviews} />
					{#if book.publishers.length || book.pubdate}<span>{book.publishers.map((p) => p.name).join(', ')}{book.publishers.length && book.pubdate ? ' · ' : ''}{formatYear(book.pubdate)}</span>{/if}
					{#if book.pages}<span>{book.pages.toLocaleString()} pages</span>{/if}
					<span class="rounded-full px-3 py-0.5 text-xs font-medium {readStatus === 'unread' ? 'bg-surface-2 text-muted' : 'bg-accent-soft text-accent'}">{STATUS_LABEL[readStatus]}{readStatus === 'in_progress' && book.progress != null ? ` · ${Math.round(book.progress)}%` : ''}</span>
					{#if archived}<span class="rounded-full bg-surface-2 px-3 py-0.5 text-xs text-muted">Hidden for you</span>{/if}
				</div>
			</div>
			<div>
				<ReadButtons {book} {readable} {canRead} {canDownload} {readStatus} row />
			</div>
		</div>

		<BookTabs bookId={book.id} {highlights} bind:reviews bind:tab wide>
			{#snippet about()}
				{#if book.description_html}
					<!-- Sanitized server-side by clean_html.clean_string. -->
					<div class="prose-book text-[1.08rem] leading-[1.8] text-fg/90">{@html book.description_html}</div>
				{/if}
				{#if book.tags.length}
					<div class="mt-10 flex flex-wrap gap-2">
						{#each book.tags as tag (tag.id)}<a class="chip px-3.5 py-1.5 text-sm" href="{base}/browse/tags/{tag.id}">{tag.name}</a>{/each}
					</div>
				{/if}
				{#each book.custom_columns.filter((c) => c.datatype === 'comments') as column (column.id)}
					<section class="mt-12">
						<h2 class="eyebrow mb-3">{column.name}</h2>
						{#each column.values as v, i (i)}
							<!-- Sanitized server-side by clean_html.clean_string. -->
							<div class="prose-book text-[1.1rem]">{@html v.value_html ?? ''}</div>
						{/each}
					</section>
				{/each}
				{#key book.id}<BookSeries {book} {series} {news} class="mt-16" />{/key}
			{/snippet}
		</BookTabs>
	</div>

	<aside class="min-w-0 self-start pt-32 text-sm" aria-label="Details">
		<BookFacts
			{book}
			class="grid gap-6 border-l border-line/70 pl-6 [&_dd]:mt-1 [&_dd]:font-text [&_dd]:text-[1.02rem] [&_dd]:text-fg/90"
			dtClass="eyebrow"
		/>
		<FetchedMetadata bookId={book.id} class="mt-6 pl-6" />
	</aside>
</article>
