<script lang="ts">
	import { plural } from '$lib/i18n';
	import { books } from '$api';
	import BookGrid from '$lib/components/BookGrid.svelte';
	import BookToolbar from '$lib/components/BookToolbar.svelte';
	import FilterButton from '$lib/components/filters/FilterButton.svelte';
	import FilteredBooks from '$lib/components/filters/FilteredBooks.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import RecapBanner from '$lib/components/RecapBanner.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import UpdateNote from '$lib/components/UpdateNote.svelte';
	import TranslationNote from '$lib/components/TranslationNote.svelte';
	import SortSelect from '$lib/components/SortSelect.svelte';
	import { BOOK_SORTS, sortedColumn } from '$lib/sorts';
	import { session } from '$lib/state/session.svelte';

	let { data } = $props();
	const list = $derived(data.list);
	const ORDER: Record<string, string> = {
		new: 'newest first',
		old: 'oldest first',
		lastread: 'last read first',
		abc: 'A to Z',
		zyx: 'Z to A',
		authaz: 'by author',
		authza: 'by author, Z to A',
		pubnew: 'newest published',
		pubold: 'oldest published',
		seriesasc: 'in series order',
		seriesdesc: 'series, last first',
		ratingdesc: 'highest rated',
		ratingasc: 'lowest rated',
		pagesasc: 'shortest first',
		pagesdesc: 'longest first'
	};

	const columnOrder = $derived(sortedColumn(list.sort, session.user?.custom_columns));

	const matching = $derived({
		total: list.total,
		fetch: (page: number, per_page: number) => books.list({ page, per_page, sort: list.sort as never, filter: data.filter })
	});
</script>

<svelte:head><title>The stacks · CWA</title></svelte:head>

<PageHeader
	heading="The stacks, *{ORDER[list.sort] ?? columnOrder ?? 'newest first'}*"
	subtitle={plural(list.total, 'book')}
>
	{#snippet actions()}
		<FilterButton filters={data.filters} />
		<SortSelect value={list.sort} options={BOOK_SORTS} />
	{/snippet}
	{#snippet tools()}<BookToolbar items={list.items} {matching} part="switches" />{/snippet}
</PageHeader>

{#if !data.filter}
	{#await data.teaser then teaser}<RecapBanner {teaser} />{/await}
	<UpdateNote />
	<TranslationNote />
{/if}

<FilteredBooks filters={data.filters} total={list.total}>
	<BookGrid
		items={list.items}
		{matching}
		inHeader
		empty={data.filter ? 'No books match these filters.' : 'The shelves are empty. Books dropped in the ingest folder will appear here.'}
	/>
	<Pager page={list.page} pages={list.pages} />
</FilteredBooks>
