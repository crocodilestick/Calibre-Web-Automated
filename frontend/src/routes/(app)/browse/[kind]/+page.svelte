<script lang="ts">
	import { base } from '$app/paths';
	import type { BrowseEntry } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Stars from '$lib/components/Stars.svelte';
	import { colorsFor } from '$lib/spines';
	import { KINDS, isNone, plural, ratingFromName } from '../kinds';
	import { inSentence } from '$lib/i18n';

	let { data } = $props();
	const info = $derived(KINDS[data.kind]);

	// Letter groups only pay off once a list is long enough to scroll through.
	const GROUP_MIN = 40;

	let filter = $state('');
	$effect(() => {
		void data.kind;
		filter = '';
	});

	/** Lowercase without accents, so "émile" matches "emile". */
	function fold(value: string): string {
		return value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
	}

	function letterOf(name: string): string {
		const first = fold(name.trim()).charAt(0).toUpperCase();
		return first >= 'A' && first <= 'Z' ? first : '#';
	}

	const query = $derived(fold(filter.trim()));
	const shown = $derived(query ? data.items.filter((e) => fold(e.name).includes(query)) : data.items);
	const none = $derived(shown.filter((e) => isNone(e.id)));
	const named = $derived(shown.filter((e) => !isNone(e.id)));

	const grouped = $derived(info.alphabetical && data.items.length >= GROUP_MIN);
	const groups = $derived.by(() => {
		const map = new Map<string, BrowseEntry[]>();
		for (const entry of named) {
			const letter = letterOf(entry.sort ?? entry.name);
			const list = map.get(letter);
			if (list) list.push(entry);
			else map.set(letter, [entry]);
		}
		return [...map].sort(([a], [b]) => (a === '#' ? -1 : b === '#' ? 1 : a.localeCompare(b)));
	});
	const letters = $derived(new Set(groups.map(([letter]) => letter)));
	const ALPHABET = ['#', ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'];

	// People and series read best as bundles of spines; the rest as a plain list.
	const bundled = $derived(['authors', 'series', 'publishers', 'tags'].includes(data.kind));
	const subtitle = $derived(info.count(data.items.length));
	const href = (entry: BrowseEntry) => `${base}/browse/${data.kind}/${encodeURIComponent(String(entry.id))}`;
</script>

<svelte:head><title>{info.label} · CWA</title></svelte:head>

<PageHeader title={info.label} {subtitle}>
	{#snippet actions()}
		{#if data.items.length > 1}
			<label class="relative block w-full sm:w-64">
				<span class="sr-only">Filter {inSentence(info.label)}</span>
				<Icon
					name="search"
					size={16}
					class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle"
				/>
				<input
					class="input pl-9"
					type="search"
					placeholder="Filter {inSentence(info.label)}"
					autocomplete="off"
					spellcheck="false"
					bind:value={filter}
				/>
			</label>
		{/if}
	{/snippet}
</PageHeader>

{#snippet bundle(entry: BrowseEntry)}
	<!-- A little row of this entry's books with a brass name plate under it. -->
	<!-- Series show the cover the user picked (Profile > Display) face-out beside fewer spines. -->
	{@const cover = entry.cover}
	{@const shown = Math.min(Math.max(entry.count - (cover ? 1 : 0), cover ? 0 : 1), cover ? 3 : 7)}
	<li>
		<a href={href(entry)} class="group flex flex-col" data-sveltekit-preload-data="hover">
			<span class="flex h-36 items-end justify-center gap-[3px] px-3" aria-hidden="true">
				{#if cover}
					<span class="mr-1 block h-32 shrink-0 shadow-[0_6px_14px_rgb(0_0_0/0.35)] transition-transform group-hover:-translate-y-1">
						<Cover src={cover.cover_url} srcset={cover.cover_srcset} alt="" title={cover.title} seed={cover.book_id} class="h-full" />
					</span>
				{/if}
				{#each Array.from({ length: shown }, (_, i) => i) as i (i)}
					{@const [bg] = colorsFor(`${entry.id}-${i}`, entry.name)}
					<span
						class="block rounded-t-[3px] shadow-[inset_-5px_0_0_rgb(0_0_0/0.18)] ring-1 ring-edge transition-transform group-hover:-translate-y-1"
						style="width:{16 + ((i * 7 + entry.name.length) % 12)}px;height:{92 + ((i * 23 + entry.name.length * 11) % 44)}px;background:{bg};transition-delay:{i * 25}ms;{i === shown - 1 && entry.count > 7 ? 'transform:rotate(-10deg);transform-origin:bottom left' : ''}"
					></span>
				{/each}
			</span>
			<span class="plank h-2.5" aria-hidden="true"></span>
			<span
				class="mx-auto -mt-px flex min-w-[70%] max-w-full flex-col items-center rounded-b-md bg-[#c59a3f] px-3.5 pt-1.5 pb-2 text-[#1a140a] shadow-[inset_0_1px_0_#e8c672,0_4px_10px_rgb(0_0_0/0.35)]"
			>
				<span class="max-w-full truncate font-serif text-lg leading-tight" class:italic={isNone(entry.id)} title={entry.name}>{entry.name}</span>
				<span class="text-[0.65rem] tracking-[0.1em] uppercase">{plural(entry.count, 'book')}</span>
			</span>
		</a>
	</li>
{/snippet}

{#snippet entryLink(entry: BrowseEntry)}
	<li>
		<a
			href={href(entry)}
			class="flex min-h-12 items-center gap-3 rounded-xl border border-line bg-surface px-4 text-[0.95rem] transition-colors hover:border-accent hover:text-accent"
			data-sveltekit-preload-data="hover"
		>
			{#if isNone(entry.id)}
				<span class="truncate text-muted italic">{entry.name}</span>
			{:else if data.kind === 'ratings'}
				<Stars rating={ratingFromName(entry.name)} size={15} />
				<span class="sr-only">{entry.name}</span>
			{:else}
				<span class="truncate font-serif text-lg" title={entry.name}>{entry.name}</span>
			{/if}
			<span class="ml-auto shrink-0 text-xs text-subtle tabular-nums" title={plural(entry.count, 'book')}>
				{entry.count.toLocaleString()}
			</span>
		</a>
	</li>
{/snippet}

{#snippet entryList(entries: BrowseEntry[])}
	{#if bundled}
		<ul class="grid grid-cols-2 gap-x-6 gap-y-10 sm:grid-cols-3 lg:grid-cols-4 2xl:grid-cols-6">
			{#each entries as entry (entry.id)}
				{@render bundle(entry)}
			{/each}
		</ul>
	{:else}
		<ul class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
			{#each entries as entry (entry.id)}
				{@render entryLink(entry)}
			{/each}
		</ul>
	{/if}
{/snippet}

{#if !data.items.length}
	<p class="rounded-xl border border-dashed border-line px-6 py-16 text-center font-serif text-xl text-muted italic">
		No {inSentence(info.label)} in your library yet.
	</p>
{:else if !shown.length}
	<p class="rounded-xl border border-dashed border-line px-6 py-16 text-center font-serif text-xl text-muted italic">
		Nothing matches “{filter.trim()}”.
	</p>
{:else if grouped}
	<nav
		class="sticky top-16 z-20 -mx-4 mb-8 flex gap-1 overflow-x-auto bg-bg/90 px-4 pb-2 backdrop-blur sm:-mx-6 sm:px-6 lg:-mx-12 lg:px-12"
		aria-label="Jump to letter"
	>
		{#each ALPHABET as letter (letter)}
			{#if letters.has(letter)}
				<a
					href="#letter-{letter === '#' ? 'other' : letter}"
					class="grid h-9 min-w-8 shrink-0 place-items-center rounded-b-md bg-surface-2 px-1 font-serif text-lg text-fg shadow-[inset_0_3px_0_rgb(0_0_0/0.25)] hover:bg-accent hover:text-accent-fg"
					>{letter}</a
				>
			{:else}
				<span
					class="hidden h-9 min-w-8 shrink-0 place-items-center px-1 font-serif text-lg text-subtle/40 sm:grid"
					aria-hidden="true"
					>{letter}</span
				>
			{/if}
		{/each}
	</nav>

	{#if none.length}
		<section class="mb-10">{@render entryList(none)}</section>
	{/if}

	{#each groups as [letter, entries] (letter)}
		<section id="letter-{letter === '#' ? 'other' : letter}" class="mb-12 scroll-mt-32">
			<h2 class="mb-6 border-b border-line pb-1 font-serif text-5xl leading-none text-accent">{letter}</h2>
			{@render entryList(entries)}
		</section>
	{/each}
{:else}
	{@render entryList(shown)}
{/if}
