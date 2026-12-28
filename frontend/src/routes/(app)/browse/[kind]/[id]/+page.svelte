<script lang="ts">
	import { browse } from '$api';
	import { invalidate } from '$app/navigation';
	import { page as pageState } from '$app/state';
	import { base } from '$app/paths';
	import BookGrid from '$lib/components/BookGrid.svelte';
	import BookToolbar from '$lib/components/BookToolbar.svelte';
	import FilterButton from '$lib/components/filters/FilterButton.svelte';
	import FilteredBooks from '$lib/components/filters/FilteredBooks.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import FollowSwitch from '$lib/components/series/FollowSwitch.svelte';
	import NextBooks from '$lib/components/series/NextBooks.svelte';
	import NextSpine, { NEXT_SPINE_WIDTH } from '$lib/components/series/NextSpine.svelte';
	import SortSelect from '$lib/components/SortSelect.svelte';
	import { browseRule } from '$lib/filters';
	import { BOOK_SORTS } from '$lib/sorts';
	import { KINDS, isNone, plural } from '../../kinds';
	import AuthorInfo from './AuthorInfo.svelte';
	import { inSentence } from '$lib/i18n';

	let { data } = $props();
	const info = $derived(KINDS[data.kind]);
	const list = $derived(data.list);
	const title = $derived(isNone(list.id) ? `No ${inSentence(info.singular)}` : list.name);

	const itself = $derived(browseRule(data.kind, String(list.id), list.name));

	// The next book stands at the end of the shelf when the books are in series order.
	const next = $derived(data.news?.next ?? null);
	const atEnd = $derived(!!next && list.sort === 'seriesasc' && list.page >= list.pages && !data.filter);

	const matching = $derived({
		total: list.total,
		fetch: (page: number, per_page: number) =>
			browse.books(data.kind, pageState.params.id ?? '', { page, per_page, sort: list.sort as never, filter: data.filter })
	});
</script>

{#snippet nextSpine()}{#if next}<NextSpine book={next} target="next-in-series" />{/if}{/snippet}

<svelte:head><title>{title} · {info.label} · CWA</title></svelte:head>

<a
	href="{base}/browse/{data.kind}"
	class="-ml-2 mb-3 inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm text-muted hover:bg-surface-2 hover:text-fg"
>
	<Icon name="chevron_left" size={16} />{info.label}
</a>

<PageHeader {title} subtitle="{info.singular} · {plural(list.total, 'book')}">
	{#snippet actions()}
		<FilterButton filters={data.filters} />
		<SortSelect value={list.sort} options={BOOK_SORTS} />
	{/snippet}
	{#snippet tools()}<BookToolbar items={list.items} {matching} part="switches" />{/snippet}
</PageHeader>

{#if data.news && (data.news.available || next)}
	<div class="-mt-2 mb-4 flex flex-wrap items-center gap-x-4">{#key list.id}<FollowSwitch seriesId={list.id} on={data.news.on} />{/key}</div>
{/if}

{#if data.kind === 'authors' && !isNone(list.id)}
	{#key list.id}<AuthorInfo id={String(list.id)} />{/key}
{/if}

<FilteredBooks
	filters={data.filters}
	total={list.total}
	context={{ kind: data.kind, id: String(list.id) }}
	saved={itself ? [itself] : null}
>
	<BookGrid items={list.items} {matching} inHeader end={atEnd ? nextSpine : undefined} endWidth={NEXT_SPINE_WIDTH + 12} empty={data.filter ? 'No books match these filters.' : 'No books to show here.'} />
	<Pager page={list.page} pages={list.pages} />
	{#if data.news}
		<div id="next-in-series" class="mt-10">
			{#key list.id}
				<NextBooks items={next ? [next] : []} alone waiting={data.news.waiting} label="Next in this series" onchanged={() => invalidate('app:series-news')} />
			{/key}
		</div>
	{/if}
</FilteredBooks>
