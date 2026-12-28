<script lang="ts">
	import type { Snippet } from 'svelte';
	import type { BookListItem } from '$api';
	import { highlight } from '$lib/highlight';
	import { spineFor } from '$lib/spines';
	import { bookView, spineWidth } from '$lib/state/view.svelte';
	import { selection, type MatchingSource } from '$lib/state/selection.svelte';
	import { switchLibrary } from '$lib/state/library';
	import { session } from '$lib/state/session.svelte';
	import BookCard from './BookCard.svelte';
	import BookToolbar from './BookToolbar.svelte';
	import Spine from './Spine.svelte';

	let {
		items,
		empty = 'No books here yet.',
		toggle = true,
		bookends = false,
		words = [],
		matching = null,
		inHeader = false,
		elsewhere,
		end,
		endWidth = 0
	}: {
		items: BookListItem[];
		empty?: string;
		toggle?: boolean;
		bookends?: boolean;
		/** Search words: matching spines light up and matched letters are marked. */
		words?: string[];
		/** The whole list behind this page, for "Select all N". */
		matching?: MatchingSource | null;
		/** The page also shows BookToolbar in its PageHeader `tools`: hide this copy from lg up. */
		inHeader?: boolean;
		/** How many books All books has for the same list, when that is known. */
		elsewhere?: number;
		/** Stands after the last spine; `endWidth` is its width in px. */
		end?: Snippet;
		endWidth?: number;
	} = $props();

	let width = $state(0);

	// Offer the books on screen to "select all on page".
	$effect(() => {
		selection.pageIds = items.map((b) => b.id);
		return () => (selection.pageIds = []);
	});
	$effect(() => {
		selection.matching = matching;
		return () => (selection.matching = null);
	});

	function onkeydown(e: KeyboardEvent) {
		if (!selection.active || !selectable) return;
		const t = e.target as HTMLElement | null;
		if (t?.closest('input, textarea, select, [contenteditable="true"]')) return;
		if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'a') {
			e.preventDefault();
			if (e.shiftKey) selection.clear();
			else selection.selectPage();
		}
	}
	const selectable = $derived(session.loggedIn && items.length > 0);

	// Each shelf holds as many books as fit; every shelf gets its own plank.
	const SPINE_GAP = 4;
	const SHELF_PAD = 32;
	const BOOKEND = 56;
	const stackRows = $derived.by(() => {
		const room = Math.max(width - SHELF_PAD - (bookends ? BOOKEND * 2 : 0), 200);
		const rows: BookListItem[][] = [];
		let row: BookListItem[] = [];
		let used = 0;
		for (const book of items) {
			const w = spineFor(book.id, book.title, 1, spineWidth.pagesOf(book)).width + SPINE_GAP;
			if (row.length && used + w > room) {
				rows.push(row);
				row = [];
				used = 0;
			}
			row.push(book);
			used += w;
		}
		if (row.length) rows.push(row);
		if (end && used + endWidth > room) rows.push([]);
		return rows;
	});

	const columns = $derived(width >= 1500 ? 8 : width >= 1100 ? 6 : width >= 800 ? 5 : width >= 560 ? 4 : width >= 400 ? 3 : 2);
	const coverRows = $derived.by(() => {
		const rows: BookListItem[][] = [];
		for (let i = 0; i < items.length; i += columns) rows.push(items.slice(i, i + columns));
		return rows;
	});
</script>

<svelte:window {onkeydown} />

{#if inHeader}
	<!-- From lg up the switches sit in the page header; only the selecting row stays here. -->
	<BookToolbar {items} {toggle} {matching} class="-mt-2 mb-4 lg:hidden" />
	<BookToolbar {items} {toggle} {matching} part="extras" class="-mt-2 mb-4 hidden lg:flex" />
{:else}
	<BookToolbar {items} {toggle} {matching} class="-mt-2 mb-4" />
{/if}

<div bind:clientWidth={width} class:select-none={selection.active}>
	{#if !items.length}
		<div class="rounded-xl border border-dashed border-line px-6 py-16 text-center font-serif text-xl text-muted italic">
			{#if session.library}
				<p>{session.library.kind === 'own' ? 'Nothing from your library here.' : `Nothing from “${session.library.name}” here.`}</p>
				{#if elsewhere !== 0}
					<button type="button" class="mt-3 font-sans text-sm text-accent not-italic hover:underline" onclick={() => switchLibrary('all')}>
						{elsewhere ? `${elsewhere.toLocaleString()} in ${session.everyBook}` : `Look in ${session.everyBook}`}
					</button>
				{/if}
			{:else}
				<p>{empty}</p>
			{/if}
		</div>
	{:else if bookView.mode !== 'covers'}
		<div class="flex flex-col gap-12">
			{#each stackRows as row, i (i)}
				<div>
					<ul class="flex items-end gap-1 px-4">
						{#if bookends}<li class="bookend mr-2" aria-hidden="true"></li>{/if}
						{#each row as book (book.id)}
							<li class="flex"><Spine {book} {words} fromCover={bookView.mode === 'cloth'} /></li>
						{/each}
						{#if end && i === stackRows.length - 1}<li class="flex">{@render end()}</li>{/if}
						{#if bookends}<li class="bookend ml-2 -scale-x-100" aria-hidden="true"></li>{/if}
					</ul>
					<div class="plank"></div>
				</div>
			{/each}
		</div>
	{:else if width}
		<!-- Wait for the first measurement (same frame): until then `columns` is 2 and every
		     cover would load a thumbnail sized for half the page. -->
		<div class="flex flex-col gap-10">
			{#each coverRows as row, r (r)}
				<div>
					<ul class="grid items-end gap-x-5 px-4" style="grid-template-columns:repeat({columns},minmax(0,1fr))">
						{#each row as book, i (book.id)}
							<li><BookCard {book} eager={r === 0 && i < columns} /></li>
						{/each}
					</ul>
					<div class="plank"></div>
					<ul class="grid gap-x-5 px-4 pt-2.5" style="grid-template-columns:repeat({columns},minmax(0,1fr))" aria-hidden="true">
						{#each row as book (book.id)}
							<li class="min-w-0">
								<p class="truncate text-sm font-medium">
									{#each highlight(book.title, words) as part, i (i)}{#if part.hit}<mark class="rounded-[2px] bg-accent text-accent-fg">{part.text}</mark>{:else}{part.text}{/if}{/each}
								</p>
								<p class="truncate text-xs text-subtle">{book.authors[0] ?? ''}</p>
							</li>
						{/each}
					</ul>
				</div>
			{/each}
		</div>
	{/if}
</div>

<style>
	/* Brass L-shaped bookends for a personal shelf. */
	.bookend {
		width: 44px;
		height: 120px;
		flex-shrink: 0;
		background: #c59a3f;
		clip-path: polygon(0 0, 30% 0, 30% 82%, 100% 82%, 100% 100%, 0 100%);
	}
</style>
