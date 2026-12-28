<script lang="ts">
	import { search } from '$api';
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import BookGrid from '$lib/components/BookGrid.svelte';
	import BookToolbar from '$lib/components/BookToolbar.svelte';
	import FilterButton from '$lib/components/filters/FilterButton.svelte';
	import FilteredBooks from '$lib/components/filters/FilteredBooks.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import SortSelect from '$lib/components/SortSelect.svelte';
	import { matches, terms } from '$lib/highlight';
	import { BOOK_SORTS } from '$lib/sorts';
	import { switchLibrary } from '$lib/state/library';
	import { session } from '$lib/state/session.svelte';
	import { SPINE_PALETTE } from '$lib/spines';

	let { data } = $props();
	const list = $derived(data.list);

	// Showing one library: say when All books has more for the same words.
	let everywhere = $state<{ q: string; filter?: string; total: number } | null>(null);
	$effect(() => {
		const { q, filter } = data;
		if (!list || !session.library) return;
		const stop = new AbortController();
		search
			.simple(q, { per_page: 1, filter }, { wholeLibrary: true, signal: stop.signal })
			.then((r) => (everywhere = { q, filter, total: r.total }))
			.catch(() => {}); // only a hint
		return () => stop.abort();
	});
	const elsewhere = $derived(session.library && everywhere?.q === data.q && everywhere.filter === data.filter ? everywhere.total : undefined);

	let query = $state('');
	// Follow the URL (top bar searches, Back) but keep what the user is typing otherwise.
	$effect.pre(() => {
		query = data.q;
	});

	function submit(event: SubmitEvent) {
		event.preventDefault();
		const q = query.trim();
		goto(q ? `${base}/search?q=${encodeURIComponent(q)}` : `${base}/search`, { keepFocus: true });
	}

	const words = $derived(terms(data.q));
	// Books found through a tag, series or publisher stay on the shelf but unlit.
	const lit = $derived(
		list?.items.filter((b) => matches(b.title, words) || b.authors.some((a) => matches(a, words))).length ?? 0
	);
	const subtitle = $derived.by(() => {
		if (!list) return '';
		const total = `${list.total.toLocaleString()} ${list.total === 1 ? 'book' : 'books'}`;
		if (!list.items.length || lit === list.items.length) return total;
		return `${total} · ${lit} lit by title or author, the rest matched on tags, series or publisher`;
	});

	// An empty shelf with a few books leaning at the end, for the blank search page.
	const idle = Array.from({ length: 9 }, (_, i) => ({
		bg: SPINE_PALETTE[(i * 3) % SPINE_PALETTE.length][0],
		w: 18 + ((i * 11) % 14),
		h: 110 + ((i * 29) % 70)
	}));

	const matching = $derived(
		list ? { total: list.total, fetch: (page: number, per_page: number) => search.simple(data.q, { page, per_page, sort: list.sort as never, filter: data.filter }) } : null
	);
</script>

<svelte:head><title>{data.q ? `${data.q} · Search` : 'Search'} · CWA</title></svelte:head>

{#snippet searchForm(autofocus: boolean)}
	<form role="search" class="flex w-full max-w-2xl gap-2" onsubmit={submit}>
		<div class="relative flex-1">
			<Icon
				name="search"
				size={16}
				class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle"
			/>
			<!-- svelte-ignore a11y_autofocus -->
			<input
				type="search"
				bind:value={query}
				placeholder="Title, author, series, tag, publisher…"
				aria-label="Search the library"
				class="input pl-9"
				{autofocus}
			/>
		</div>
		<button class="btn-primary" type="submit">Search</button>
	</form>
{/snippet}

{#if list}
	<PageHeader heading="Looking for *“{data.q}”*" {subtitle}>
		{#snippet actions()}
			<FilterButton filters={data.filters} />
			<SortSelect value={list.sort} options={BOOK_SORTS} />
		{/snippet}
		{#snippet tools()}<BookToolbar items={list.items} {matching} part="switches" />{/snippet}
	</PageHeader>

	<!-- The top bar carries the search field from small screens up; phones get it here. -->
	<div class="mb-6 sm:hidden">{@render searchForm(false)}</div>

	<FilteredBooks filters={data.filters} total={list.total} context={{ search: data.q }} saved={null}>
		<BookGrid
			items={list.items}
			{matching}
			inHeader
			{words}
			empty={data.filter ? `No books match “${data.q}” with these filters.` : `No books match “${data.q}”. Try fewer words.`}
			{elsewhere}
		/>
		{#if list.items.length && elsewhere && elsewhere > list.total}
			<p class="mt-6 text-sm text-muted">
				<button type="button" class="text-accent hover:underline" onclick={() => switchLibrary('all')}>{session.everyBook}: {elsewhere.toLocaleString()}</button>
			</p>
		{/if}
		<Pager page={list.page} pages={list.pages} />
	</FilteredBooks>
{:else}
	<PageHeader heading="Find a *book.*" />
	<div class="mx-auto flex max-w-2xl flex-col items-center gap-6 py-8 text-center">
		<div class="w-full max-w-sm" aria-hidden="true">
			<div class="flex h-48 items-end justify-end gap-[3px] px-6">
				{#each idle as b, i (i)}
					<span
						class="shrink-0 rounded-t-[3px] shadow-[inset_-5px_0_0_rgb(0_0_0/0.2)] ring-1 ring-edge"
						style="width:{b.w}px;height:{b.h}px;background:{b.bg};{i === 0
							? 'transform:rotate(-14deg);transform-origin:bottom right'
							: ''}"
					></span>
				{/each}
			</div>
			<div class="plank"></div>
		</div>
		<p class="font-serif text-xl text-muted italic">
			Name a title, author, series, tag or publisher and the matching books light up on the shelf.
		</p>
		{@render searchForm(true)}
		<p class="text-sm text-muted">
			To narrow the whole library by tags, rating, language, dates and more, press <b class="font-medium">Filter</b> on
			<a class="text-accent hover:underline" href="{base}/">the main page</a> or on any search.
		</p>
	</div>
{/if}
