<script lang="ts">
	import { base } from '$app/paths';
	import { readHref, readerRank, READER_FORMATS } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import BookActions from '$lib/components/book/BookActions.svelte';
	import FetchedMetadata from '$lib/components/book/FetchedMetadata.svelte';
	import BookTabs from '$lib/components/book/BookTabs.svelte';
	import ReaderRating from '$lib/components/book/ReaderRating.svelte';
	import ReadButtons from '$lib/components/book/ReadButtons.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import BookSeries from '$lib/components/series/BookSeries.svelte';
	import Stars from '$lib/components/Stars.svelte';
	import { coverWash } from '$lib/cover-wash';
	import { bookTabs, type BookTab } from '$lib/book/tabs';
	import { formatDate, formatYear, seriesIndex } from '$lib/format';
	import { session } from '$lib/state/session.svelte';
	import { page } from '$app/state';
	import BookWide from './wide/BookWide.svelte';

	let { data } = $props();
	const book = $derived(data.book);
	const series = $derived(data.series);
	// Writable deriveds: the action panel updates them in place, a new load resets them.
	let readStatus = $derived(book.read_status);
	let archived = $derived(book.archived);
	let reviews = $derived(data.reviews);
	// Every book opens at About; a reload of the same one stays where it was.
	const bookId = $derived(book.id);
	let tab = $derived.by<BookTab>(() => {
		void bookId;
		return 'about';
	});

	/** From the stars under the title; only when there is a tab to go to. */
	const openReviews = $derived(
		bookTabs(reviews, data.highlights.length).length
			? () => {
					tab = 'reviews';
					document.getElementById('book-tabs')?.scrollIntoView({ block: 'nearest' });
				}
			: undefined
	);

	// Best format first: the main button opens it.
	const readable = $derived(
		book.formats
			.filter((f) => READER_FORMATS.has(f.format.toUpperCase()))
			.sort((a, b) => readerRank(a.format) - readerRank(b.format))
	);
	const canRead = $derived(session.can('viewer') && readable.length > 0);
	const canDownload = $derived(session.can('download') && book.formats.length > 0);

	// Large screens get their own layout (wide/BookWide.svelte) instead of a stretched column.
	const WIDE = '(min-width: 1700px)';
	let isWide = $state(window.matchMedia(WIDE).matches);
	$effect(() => {
		const mq = window.matchMedia(WIDE);
		const on = () => (isWide = mq.matches);
		mq.addEventListener('change', on);
		return () => mq.removeEventListener('change', on);
	});

	// The blurred-cover backdrop, drawn once into a small picture (see $lib/cover-wash).
	let wash = $state<{ for: string; src: string } | null>(null);
	$effect(() => {
		const url = book.cover_url;
		if (!url) return;
		let live = true;
		coverWash(url).then((src) => live && src && (wash = { for: url, src }));
		return () => (live = false);
	});

	const STATUS_LABEL = { finished: 'Read', in_progress: 'Reading', unread: 'Unread' } as const;

	function displayValue(value: unknown): string {
		if (typeof value === 'boolean') return value ? 'Yes' : 'No';
		if (value === null || value === undefined) return '';
		return String(value);
	}
</script>

<svelte:head><title>{book.title} · CWA</title></svelte:head>

{#if wash && wash.for === book.cover_url}
	<!-- The cover, blurred into a wash of its own colours behind the page, like the classic UI. -->
	{#key wash.src}
		<img class="cover-wash" src={wash.src} alt="" aria-hidden="true" />
	{/key}
{/if}

<nav aria-label="Breadcrumb" class="mb-6 flex flex-wrap gap-2 text-sm text-subtle">
	<a class="hover:text-accent" href="{base}/">The stacks</a>
	{#if book.series}<span aria-hidden="true">/</span><a class="hover:text-accent" href="{base}/browse/series/{book.series.id}">{book.series.name}</a>{/if}
	<span aria-hidden="true">/</span><span class="min-w-0 text-fg [overflow-wrap:anywhere]">{book.title}</span>
</nav>

{#if isWide}
	<BookWide {book} {series} news={data.news} {readable} {canRead} {canDownload} highlights={data.highlights} {openReviews} bind:readStatus bind:archived bind:reviews bind:tab />
{:else}
<!--
	Phones read top to bottom: cover, title, read buttons, description, shelf tools, details.
	From md up the two columns come back: the `contents` wrappers turn into real columns there,
	so the `order-*` classes below only apply on phones.
-->
<article class="grid grid-cols-1 gap-7 md:grid-cols-[minmax(13rem,17rem)_1fr] md:gap-10 lg:gap-16">
	<div class="contents md:row-span-2 md:block md:w-full">
		<div class="order-1 mx-auto w-40 sm:w-48 md:mx-0 md:w-full md:-rotate-2 md:transition-transform md:hover:rotate-0" data-book-cover>
			<Cover
				src={book.cover_url}
				srcset={book.cover_srcset}
				alt="Cover of {book.title}"
				title={book.title}
				author={book.authors[0]?.name ?? ''}
				seed={book.id}
				eager
				oversample={1.5}
				class="shadow-[-18px_30px_50px_rgb(0_0_0/0.55)]"
			/>
		</div>

		<div class="order-3 flex flex-col gap-2 md:mt-10">
			<ReadButtons {book} {readable} {canRead} {canDownload} {readStatus} />
			{#if canRead && readable.length > 1}
				<p class="mt-1 text-center text-xs text-subtle">
					Also opens as
					{#each readable.slice(1) as f, i (f.format)}{i ? ', ' : ''}<a
							class="text-accent hover:underline"
							href={readHref(book.id, f, base)}>{f.format}</a
						>{/each}
				</p>
			{/if}
		</div>

		<div class="order-5 -mt-6 empty:hidden md:mt-0">
			<BookActions {book} bind:readStatus bind:archived />
		</div>
	</div>

	<div class="contents min-w-0 max-w-3xl md:block">
		<header class="order-2 text-center md:text-left">
		{#if book.series}
			<a href="{base}/browse/series/{book.series.id}" class="eyebrow relative z-10 text-accent hover:underline">
				{book.series.name} · Book {seriesIndex(book.series_index)}
			</a>
		{/if}
		<h1 class="mt-3 font-serif text-5xl wrap-anywhere leading-[0.9] [text-wrap:balance] sm:text-6xl md:leading-[0.88] tracking-[-0.02em] md:text-7xl lg:text-[7rem]">{book.title}</h1>
		{#if book.subtitle}
			<p class="mt-3 font-serif text-2xl [text-wrap:balance] text-fg/80 sm:text-3xl">{book.subtitle}</p>
		{/if}
		{#if book.authors.length}
			<p class="mt-3 font-serif text-2xl text-muted italic sm:text-3xl md:mt-4">
				by {#each book.authors as author, i (author.id)}{i ? ', ' : ''}<a
						class="underline decoration-line underline-offset-[6px] hover:text-accent hover:decoration-accent"
						href="{base}/browse/authors/{author.id}">{author.name}</a
					>{/each}
			</p>
		{/if}

		<div class="mt-5 flex flex-wrap items-center justify-center gap-x-5 gap-y-2 text-sm text-subtle md:mt-6 md:justify-start">
			<ReaderRating rating={book.rating} {reviews} onopen={openReviews} />
			{#if book.publishers.length || book.pubdate}
				<span>{book.publishers.map((p) => p.name).join(', ')}{book.publishers.length && book.pubdate ? ' · ' : ''}{formatYear(book.pubdate)}</span>
			{/if}
			{#each book.languages as lang (lang.id)}<span>{lang.name}</span>{/each}
			<span
				class="rounded-full px-3 py-0.5 text-xs font-medium {readStatus === 'unread'
					? 'bg-surface-2 text-muted'
					: 'bg-accent-soft text-accent'}">{STATUS_LABEL[readStatus]}{readStatus === 'in_progress' && book.progress != null ? ` · ${Math.round(book.progress)}%` : ''}</span
			>
			{#if archived}
				<span class="inline-flex items-center gap-1 rounded-full bg-surface-2 px-3 py-0.5 text-xs text-muted">
					<Icon name="eye_off" size={12} />Hidden for you
				</span>
			{/if}
		</div>
		</header>

		<div class="order-4 min-w-0">
			<BookTabs bookId={book.id} highlights={data.highlights} bind:reviews bind:tab>
				{#snippet about()}
				{#if book.description_html}
					<!-- Sanitized server-side by clean_html.clean_string. -->
					<div class="prose-book max-w-[68ch] text-[1.08rem] leading-[1.75] text-fg/85">{@html book.description_html}</div>
				{/if}

				{#if book.tags.length}
					<div class="mt-8 flex flex-wrap gap-2">
						{#each book.tags as tag (tag.id)}
							<a class="chip px-3 py-1 text-[0.8rem]" href="{base}/browse/tags/{tag.id}">{tag.name}</a>
						{/each}
					</div>
				{/if}

				{#key book.id}<BookSeries {book} {series} news={data.news} class="mt-12" />{/key}

				{#each book.custom_columns.filter((c) => c.datatype === 'comments' && !(book.subtitle && c.id === book.subtitle_column)) as column (column.id)}
					<section class="mt-8">
						<h2 class="eyebrow mb-2">{column.name}</h2>
						{#each column.values as v, i (i)}
							<!-- Sanitized server-side by clean_html.clean_string. -->
							<div class="prose-book">{@html v.value_html ?? ''}</div>
						{/each}
					</section>
				{/each}
				{/snippet}
			</BookTabs>
		</div>
	</div>
	<aside class="order-6 min-w-0 max-w-3xl md:col-start-2" aria-label="Details">
		<dl class="grid grid-cols-[max-content_1fr] gap-x-8 gap-y-2.5 border-t border-line pt-6 text-sm">
			{#if book.publishers.length}
				<dt class="text-subtle">Publisher</dt>
				<dd>
					{#each book.publishers as p, i (p.id)}{i ? ', ' : ''}<a class="hover:text-accent" href="{base}/browse/publishers/{p.id}">{p.name}</a>{/each}
				</dd>
			{/if}
			{#if book.pubdate}<dt class="text-subtle">Published</dt><dd>{formatDate(book.pubdate)}</dd>{/if}
			{#if book.pages}<dt class="text-subtle">Pages</dt><dd>{book.pages.toLocaleString()}</dd>{/if}
			{#if book.languages.length}
				<dt class="text-subtle">Language</dt>
				<dd>
					{#each book.languages as lang, i (lang.id)}{i ? ', ' : ''}<a class="hover:text-accent" href="{base}/browse/languages/{lang.id}">{lang.name}</a>{/each}
				</dd>
			{/if}
			{#if book.formats.length}
				<dt class="text-subtle">Formats</dt>
				<dd>
					{#each book.formats as f, i (f.format)}{i ? ', ' : ''}<a class="hover:text-accent" href="{base}/browse/formats/{f.format}">{f.format}</a>{#if f.converted_from}<span class="text-subtle" title="CWA converted this {f.format} from a {f.converted_from} file when importing it"> (from {f.converted_from})</span>{/if}{/each}
				</dd>
			{/if}
			{#if book.date_added}<dt class="text-subtle">Added</dt><dd>{formatDate(book.date_added)}</dd>{/if}
			{#each book.custom_columns.filter((c) => !(book.subtitle && c.id === book.subtitle_column)) as column (column.id)}
				{#if column.datatype !== 'comments'}
					<dt class="text-subtle">{column.name}</dt>
					<dd>
						{#if column.datatype === 'rating'}
							<Stars rating={Number(column.values[0]?.value ?? 0)} size={14} />
						{:else}
							{column.values.map((v) => displayValue(v.value) + (v.extra != null ? ` [${seriesIndex(v.extra)}]` : '')).join(', ')}
						{/if}
					</dd>
				{/if}
			{/each}
			{#if book.identifiers.length}
				<dt class="text-subtle">Links</dt>
				<dd class="flex flex-wrap gap-x-4 gap-y-1">
					{#each book.identifiers as ident (ident.type + ident.val)}
						{#if ident.url}
							<a class="inline-flex items-center gap-1 text-accent hover:underline" href={ident.url} target="_blank" rel="noopener noreferrer"
								>{ident.label}<Icon name="external" size={12} /></a
							>
						{:else}
							<span class="text-subtle">{ident.label}: {ident.val}</span>
						{/if}
					{/each}
				</dd>
			{/if}
		</dl>
		<FetchedMetadata bookId={book.id} class="mt-5" />
	</aside>
</article>
{/if}


<style>
	/* Blur, saturation and the fade down the page are already in the picture, so this is a
	   plain stretched image: nothing for the GPU to redo while things move over it. */
	.cover-wash {
		position: fixed;
		inset: 0;
		z-index: -1;
		width: 100%;
		height: 100%;
		pointer-events: none;
		opacity: 0.3;
		animation: cover-wash-in 0.8s ease-out;
	}
	:global(:root[data-theme='light']) .cover-wash {
		opacity: 0.2;
	}
	@keyframes cover-wash-in {
		from {
			opacity: 0;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.cover-wash {
			animation: none;
		}
	}
</style>
