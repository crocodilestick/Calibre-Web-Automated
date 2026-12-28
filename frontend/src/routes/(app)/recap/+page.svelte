<script lang="ts">
	import { base } from '$app/paths';
	import type { BookListItem, RecapBook } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Spine from '$lib/components/Spine.svelte';
	import { canShareImages, downloadCard, drawCard, shareCard } from '$lib/recap/card';
	import {
		MONTHS,
		MONTHS_SHORT,
		WEEKDAYS,
		byMonth,
		calendarWeeks,
		dayLabel,
		headline,
		hoursLabel,
		monthColumns,
		plural,
		rangeLabel
	} from '$lib/recap/shape';
	import { colorsFor } from '$lib/spines';
	import { SLOTS } from '$lib/stats/palette';

	let { data } = $props();
	const r = $derived(data.recap);
	const count = $derived(r.finished.count);
	const months = $derived(byMonth(r.finished.books));
	const weeks = $derived(calendarWeeks(r.year, r.calendar));
	const monthCols = $derived(monthColumns(weeks));
	const stackMax = $derived(Math.max(1, ...r.months));
	/** Flat books in the monthly stacks: thinner when one month holds many, so the busiest fits. */
	const bookThickness = $derived(Math.max(2, Math.min(10, Math.floor(170 / stackMax) - 1)));
	/** Spines on the year's shelf shrink as the year fills up. */
	const shelfScale = $derived(count > 40 ? 0.55 : count > 24 ? 0.66 : 0.82);
	const tagMax = $derived(Math.max(1, ...r.top_tags.map((t) => t.count)));
	const hours = $derived(hoursLabel(r.kobo_minutes));
	const thisYear = new Date().getFullYear();

	/** Spine wants a list row; these are all finished, so no ribbon on each one. */
	function asListItem(b: RecapBook): BookListItem {
		return {
			id: b.id,
			title: b.title,
			authors: b.authors,
			series: b.series,
			series_id: null,
			series_index: b.series_index,
			cover_url: b.cover_url,
			cover_srcset: b.cover_srcset,
			formats: [],
			date_added: null,
			last_modified: null,
			read: true,
			read_status: 'unread',
			archived: false,
			pages: b.pages
		};
	}

	const ledger = $derived(
		[
			{ value: count, label: count === 1 ? 'book finished' : 'books finished' },
			r.finished.pages ? { value: r.finished.pages, label: r.finished.pages_known < count ? 'pages counted' : 'pages' } : null,
			{ value: r.authors_count, label: r.authors_count === 1 ? 'author' : 'authors' },
			{ value: r.active_days, label: r.active_days === 1 ? 'day with books' : 'days with books' },
			r.streak.days > 1 ? { value: r.streak.days, label: 'day streak' } : null,
			r.highlights ? { value: r.highlights, label: r.highlights === 1 ? 'highlight' : 'highlights' } : null
		].filter((x): x is { value: number; label: string } => x !== null)
	);

	const notes = $derived(
		[
			{ book: r.first, label: 'First of the year', note: r.first ? `Finished ${dayLabel(r.first.finished)}` : '' },
			{ book: r.last, label: 'Last so far', note: r.last ? `Finished ${dayLabel(r.last.finished)}` : '' },
			{ book: r.longest, label: 'Longest', note: r.longest?.pages ? plural(r.longest.pages, 'page') : '' },
			{ book: r.shortest, label: 'Shortest', note: r.shortest?.pages ? plural(r.shortest.pages, 'page') : '' },
			{ book: r.oldest, label: 'Oldest', note: r.oldest?.published ? `Published ${r.oldest.published}` : '' }
		].filter((n): n is { book: RecapBook; label: string; note: string } => n.book !== null)
	);

	// Share image: drawn on demand, previewed in a dialog, saved or shared from there.
	let sharing = $state(false);
	let titles = $state(false);
	let favourites = $state(true);
	let canvas = $state<HTMLCanvasElement>();
	let shareError = $state('');
	const canShare = canShareImages();
	$effect(() => {
		if (!sharing || !canvas) return;
		const opts = { titles, favourites };
		drawCard(canvas, r, opts).catch((e) => (shareError = e instanceof Error ? e.message : String(e)));
	});
	async function act(fn: (c: HTMLCanvasElement, y: number) => Promise<void>) {
		if (!canvas) return;
		shareError = '';
		try {
			await fn(canvas, r.year);
		} catch (e) {
			shareError = e instanceof Error ? e.message : 'The image could not be saved.';
		}
	}
</script>

<svelte:head><title>Your {r.year} in books</title></svelte:head>

<div class="recap mx-auto max-w-6xl">
	<PageHeader heading="Your *{r.year} in books*" subtitle={count ? headline(r) : ''}>
		{#snippet actions()}
			<div class="flex flex-wrap items-center gap-2">
				{#if r.years.length > 1}
					<nav class="flex flex-wrap gap-1" aria-label="Year">
						{#each r.years as y (y)}
							<a
								href="{base}/recap{y === thisYear ? '' : `?year=${y}`}"
								class="chip {y === r.year ? 'is-on' : ''}"
								aria-current={y === r.year ? 'page' : undefined}>{y}</a
							>
						{/each}
					</nav>
				{/if}
				<button class="btn-brass" onclick={() => (sharing = true)}><Icon name="image" size={16} /> Share image</button>
			</div>
		{/snippet}
	</PageHeader>

	{#if !count}
		<section class="rounded-lg border border-line bg-surface p-8">
			<div class="plank mb-6 max-w-md"></div>
			<h2 class="font-serif text-3xl">The {r.year} shelf is still empty.</h2>
			<p class="mt-2 max-w-prose text-sm text-muted">
				A book lands here on the day it is marked as read: by finishing it on a synced Kobo or KOReader, or with
				Mark as read on its page.
				{#if r.active_days}You still had books open on {plural(r.active_days, 'day')} this year.{/if}
			</p>
		</section>
	{:else}
		<!-- The year's shelf: every finished book, in the order it was finished, a plank per month. -->
		<section aria-label="Books finished in {r.year}, in order" class="mb-12">
			<div class="thin-scroll -mx-2 overflow-x-auto px-2 pt-4 pb-2">
				<div class="flex min-w-max items-end">
					{#each months as books, m (m)}
						{#if books.length}
							<div class="month flex flex-col">
								<div class="flex items-end gap-1 px-2">
									{#each books as book (book.id)}
										<Spine book={asListItem(book)} scale={shelfScale} selectable={false} />
									{/each}
								</div>
								<div class="plank rounded-none"></div>
								<span class="eyebrow mt-3 px-2 {m === r.busiest_month ? 'text-accent' : ''}">{MONTHS_SHORT[m]}</span>
							</div>
						{/if}
					{/each}
				</div>
			</div>
		</section>
	{/if}

	<!-- The ledger -->
	<dl class="mb-12 grid grid-cols-2 gap-x-6 gap-y-6 border-y border-line py-6 sm:grid-cols-3 lg:grid-cols-6">
		{#each ledger as item (item.label)}
			<div>
				<dt class="eyebrow">{item.label}</dt>
				<dd class="mt-1 font-serif text-5xl leading-none tabular-nums">{item.value.toLocaleString()}</dd>
			</div>
		{/each}
	</dl>

	<div class="mb-12 grid grid-cols-1 gap-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
		<!-- Monthly stacks: books lying flat, one per finished book. -->
		<section aria-labelledby="by-month">
			<h2 id="by-month" class="font-serif text-3xl">Month by month</h2>
			<p class="mt-1 text-sm text-muted">
				{#if r.busiest_month !== null && r.months[r.busiest_month]}
					{MONTHS[r.busiest_month]} was your busiest month: {plural(r.months[r.busiest_month], 'book')}.
				{:else}Nothing finished yet this year.{/if}
			</p>
			<div class="mt-6 flex h-52 items-end gap-1.5">
				{#each months as books, m (m)}
					<div class="flex h-full min-w-0 flex-1 flex-col items-center justify-end" title="{MONTHS[m]}: {plural(books.length, 'book')}">
						{#if books.length}<span class="mb-1 text-xs text-muted tabular-nums">{books.length}</span>{/if}
						<div class="flex w-full flex-col-reverse items-center gap-px">
							{#each books as book (book.id)}
								{@const [bg] = colorsFor(book.id, book.title)}
								<span
									class="block rounded-[1px]"
									style="background:{bg};width:{60 + ((book.id * 37) % 35)}%;height:{bookThickness}px"
								></span>
							{/each}
						</div>
						<div class="plank mt-0.5 h-1.5 w-full rounded-none border-t-2"></div>
						<span class="mt-2 text-[0.65rem] tracking-wider uppercase {m === r.busiest_month ? 'text-accent' : 'text-subtle'}">{MONTHS_SHORT[m][0]}</span>
					</div>
				{/each}
			</div>
		</section>

		<!-- Days with books -->
		<section aria-labelledby="days">
			<h2 id="days" class="font-serif text-3xl">Days with books</h2>
			<p class="mt-1 text-sm text-muted">
				{#if r.streak.days > 1}
					Your longest run was {plural(r.streak.days, 'day')} in a row, {rangeLabel(r.streak.from, r.streak.to)}.
				{:else if r.active_days}{plural(r.active_days, 'day')} with something read, opened or finished.
				{:else}No reading recorded yet.{/if}
				{#if r.busiest_weekday !== null}{WEEKDAYS[r.busiest_weekday]} were your day.{/if}
			</p>
			<div class="relative mt-6 pt-5">
				{#each monthCols as mc (mc.month)}
					<span class="absolute top-0 text-[0.65rem] text-subtle" style="left:{(mc.column / weeks.length) * 100}%">{MONTHS_SHORT[mc.month]}</span>
				{/each}
				<div class="cal" style="--weeks:{weeks.length}" role="img" aria-label="{r.active_days} days with reading activity in {r.year}">
					{#each weeks as week, w (w)}
						{#each week as cell, d (d)}
							{#if cell}
								<span class="day lvl-{cell.level}" style="grid-column:{w + 1};grid-row:{d + 1}" title="{dayLabel(cell.iso)}{cell.count ? `: ${cell.count}` : ''}"></span>
							{/if}
						{/each}
					{/each}
				</div>
			</div>
		</section>
	</div>

	{#if count}
		<div class="mb-12 grid grid-cols-1 gap-10 md:grid-cols-2">
			<section aria-labelledby="authors">
				<h2 id="authors" class="font-serif text-3xl">Who you read</h2>
				<ol class="mt-5 flex flex-col gap-3">
					{#each r.top_authors as a, i (a.name)}
						<li class="flex items-center gap-3">
							<span class="w-5 font-serif text-xl text-subtle tabular-nums">{i + 1}</span>
							<span class="min-w-0 flex-1 truncate {i === 0 ? 'font-serif text-2xl' : ''}">{a.name}</span>
							<span class="flex items-end gap-[2px]" aria-hidden="true">
								{#each Array(Math.min(a.count, 12)) as _, k (k)}
									<span class="block w-1.5 rounded-t-[1px]" style="height:{14 + ((k * 7) % 9)}px;background:{colorsFor(k, a.name)[0]}"></span>
								{/each}
							</span>
							<span class="w-14 text-right text-sm text-muted tabular-nums">{plural(a.count, 'book')}</span>
						</li>
					{/each}
				</ol>
			</section>

			<section aria-labelledby="tags">
				<h2 id="tags" class="font-serif text-3xl">What you read</h2>
				{#if r.top_tags.length}
					<ul class="mt-5 flex flex-col gap-2.5">
						{#each r.top_tags as t, i (t.name)}
							<li class="grid grid-cols-[minmax(0,9rem)_1fr_2rem] items-center gap-3 text-sm">
								<span class="truncate">{t.name}</span>
								<span class="h-2.5 rounded-sm" style="width:{(t.count / tagMax) * 100}%;background:{SLOTS[i % SLOTS.length]}"></span>
								<span class="text-right text-muted tabular-nums">{t.count}</span>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="mt-3 text-sm text-muted">These books carry no tags.</p>
				{/if}
				{#if r.series.length}
					<h3 class="eyebrow mt-8 mb-3">Series you moved along</h3>
					<div class="flex flex-wrap gap-2">
						{#each r.series as s (s.name)}
							<span class="chip">{s.name}{#if s.count > 1}<span class="ml-1.5 text-accent">×{s.count}</span>{/if}</span>
						{/each}
					</div>
				{/if}
			</section>
		</div>

		<section aria-labelledby="notes" class="mb-12">
			<h2 id="notes" class="font-serif text-3xl">Shelf notes</h2>
			<div class="mt-5 grid grid-cols-2 gap-6 sm:grid-cols-3 lg:grid-cols-5">
				{#each notes as n (n.label)}
					<a href="{base}/book/{n.book.id}" class="group block">
						<span class="eyebrow mb-2 block text-accent">{n.label}</span>
						<Cover
							src={n.book.cover_url}
							srcset={n.book.cover_srcset}
							alt={n.book.title}
							title={n.book.title}
							author={n.book.authors[0]}
							seed={n.book.id}
							class="shadow-[var(--cwa-shadow)] transition-transform group-hover:-translate-y-1"
						/>
						<span class="mt-3 block truncate font-serif text-lg leading-tight">{n.book.title}</span>
						<span class="block truncate text-xs text-muted">{n.note}</span>
					</a>
				{/each}
			</div>
		</section>
	{/if}

	<footer class="mb-6 max-w-prose text-xs leading-relaxed text-subtle">
		How this is counted: a book counts in the year it was marked as read, so marking old books as read today puts
		them here. Days with books are days you opened, downloaded, sent, highlighted, started or finished a book.
		{#if hours}Your Kobo reported {hours} of reading.{/if}
		Only you see this page.
	</footer>
</div>

{#if sharing}
	<div class="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="presentation" onclick={(e) => e.target === e.currentTarget && (sharing = false)}>
		<div class="flex max-h-full w-full max-w-md flex-col gap-4 overflow-auto rounded-lg border border-line bg-surface p-5" role="dialog" aria-modal="true" aria-labelledby="share-title">
			<div class="flex items-center justify-between">
				<h2 id="share-title" class="font-serif text-2xl">Share your {r.year}</h2>
				<button class="btn-ghost" onclick={() => (sharing = false)} aria-label="Close"><Icon name="x" size={18} /></button>
			</div>
			<canvas bind:this={canvas} class="aspect-[4/5] w-full rounded-md" aria-label="Preview of the image"></canvas>
			<label class="flex items-center gap-2 text-sm"><input type="checkbox" bind:checked={titles} /> Print titles on the spines</label>
			<label class="flex items-center gap-2 text-sm"><input type="checkbox" bind:checked={favourites} /> Name my top author and tag</label>
			<p class="text-xs text-subtle">The image is made in your browser. Nothing is uploaded.</p>
			{#if shareError}<p class="text-sm text-danger">{shareError}</p>{/if}
			<div class="flex flex-wrap justify-end gap-2">
				{#if canShare}<button class="btn-outline" onclick={() => act(shareCard)}><Icon name="share" size={16} /> Share</button>{/if}
				<button class="btn-brass" onclick={() => act(downloadCard)}><Icon name="download" size={16} /> Save image</button>
			</div>
		</div>
	</div>
{/if}

<style>
	.cal {
		display: grid;
		grid-template-columns: repeat(var(--weeks), minmax(0, 1fr));
		grid-template-rows: repeat(7, auto);
		gap: 2px;
	}
	.day {
		display: block;
		aspect-ratio: 1;
		border-radius: 2px;
		background: var(--stat-ground);
	}
	.lvl-1 { background: color-mix(in srgb, var(--stat-glow) 28%, var(--stat-ground)); }
	.lvl-2 { background: color-mix(in srgb, var(--stat-glow) 50%, var(--stat-ground)); }
	.lvl-3 { background: color-mix(in srgb, var(--stat-glow) 74%, var(--stat-ground)); }
	.lvl-4 { background: var(--stat-glow); }
	.chip.is-on {
		border-color: var(--color-accent);
		color: var(--color-accent);
	}
</style>
