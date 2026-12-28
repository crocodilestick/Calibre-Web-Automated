<script lang="ts">
	// The reader for books and comics (foliate). Full screen, outside the app's sidebar layout: a bar with the
	// title and tools, the book, and a walnut progress plank. The place is saved to
	// the server (and from there to KOReader and Kobo) a moment after each move.
	import { onMount, tick, untrack } from 'svelte';
	import '$lib/reader/reader.css';
	import { base } from '$app/paths';
	import { COMICS, reader } from '$api';
	import { Highlighter } from '$lib/reader/highlighter.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import FoliateView from '$lib/components/reader/FoliateView.svelte';
	import HighlightTools from '$lib/components/reader/HighlightTools.svelte';
	import ReaderSettings from '$lib/components/reader/ReaderSettings.svelte';
	import type { FoliateBook, RelocateDetail, SearchExcerpt, TocItem } from '$lib/reader/foliate';
	import { labelComicPages } from '$lib/reader/foliate';
	import type { ReaderPlace } from '$api';
	import {
		chooseStart,
		otherPlace,
		pageLabelText,
		placeFraction,
		placeName,
		readLocal,
		savedAgo,
		startNote,
		writeLocal,
		type OpenAt
	} from '$lib/reader/position';
	import { timeReading } from '$lib/reader/reading-time';
	import { keepAwake } from '$lib/reader/wake-lock';
	import { THEMES, chromeColors, loadSettings, saveSettings, setNightGround, type ReaderSettings as Settings } from '$lib/reader/settings';
	import { paletteGround, setThemeColor, theme as appTheme } from '$lib/state/theme.svelte';
	setNightGround(paletteGround(appTheme.palette));
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	const book = $derived(data.book);
	let settings = $state<Settings>(loadSettings(appTheme.choice));
	$effect(() => saveSettings(settings));

	// Read once per book: the view below is keyed on it, so a new value reopens the book.
	// The browser's own copy as it was on opening, before this visit overwrites it.
	const localAtOpen = $derived(data.book ? readLocal(data.book.book_id, data.book.format) : null);
	const openAt: OpenAt = $derived(data.book ? chooseStart(data.book.start, localAtOpen, data.book.can_save) : { showTextStart: true });

	let viewer = $state<FoliateView>();
	let toc = $state<TocItem[]>([]);
	let dir = $state<'ltr' | 'rtl' | 'auto'>('ltr');
	let ready = $state(false);
	let failed = $state(false);
	let fraction = $state(0);
	let chapter = $state('');
	let currentHref = $state<string | null>(null);
	let pageLabel = $state<string | null>(null);
	let panel = $state<'toc' | 'settings' | 'search' | null>(null);
	let chromeHidden = $state(false);
	/** A saved place far from where the book opened, offered once. */
	let offer = $state<ReaderPlace | null>(null);
	let saveState = $state<'idle' | 'saving' | 'saved' | 'offline'>('idle');
	let fullscreen = $state(false);
	const tools = new Highlighter({
		book: () => book,
		where: () => ({ chapter, fraction }),
		clearSelection: () => viewer?.clearSelection()
	});

	/** Taps near the sides turn the page; the rest show or hide the bars. */
	function onTap(at: number) {
		const edge = Math.min(0.16, 80 / window.innerWidth);
		if (at < edge) viewer?.prev();
		else if (at > 1 - edge) viewer?.next();
		else chromeHidden = !chromeHidden;
	}

	// ---- search ----------------------------------------------------------------
	interface Hit {
		cfi: string;
		excerpt: SearchExcerpt;
		n: number;
	}
	let query = $state('');
	let matchCase = $state(false);
	let wholeWords = $state(false);
	let groups = $state<{ label: string; hits: Hit[] }[]>([]);
	let hitCount = $state(0);
	let searching = $state(false);
	let searchProgress = $state(0);
	/** The query the shown results are for. */
	let searched = $state('');
	/** Index of the match last jumped to, -1 for none. */
	let hitAt = $state(-1);
	let searchInput = $state<HTMLInputElement>();
	let searchRun = 0;
	let searchTimer: ReturnType<typeof setTimeout> | undefined;
	const allHits = $derived(groups.flatMap((g) => g.hits));

	function clearResults() {
		searchRun++;
		clearTimeout(searchTimer);
		viewer?.clearSearch();
		groups = [];
		hitCount = 0;
		hitAt = -1;
		searched = '';
		searching = false;
	}

	async function runSearch() {
		clearTimeout(searchTimer);
		const q = query.trim();
		if (!q) return clearResults();
		if (!viewer || (q === searched && !searching)) return;
		const run = ++searchRun;
		groups = [];
		hitCount = 0;
		hitAt = -1;
		searched = q;
		searching = true;
		searchProgress = 0;
		try {
			for await (const ev of viewer.search(q, { matchCase, matchWholeWords: wholeWords })) {
				if (run !== searchRun) return;
				if (ev === 'done') break;
				if ('progress' in ev) searchProgress = ev.progress;
				else if (ev.subitems?.length) {
					const hits = ev.subitems.map((h, i) => ({ ...h, n: hitCount + i }));
					hitCount += hits.length;
					groups = [...groups, { label: ev.label?.trim() || 'Untitled', hits }];
				}
			}
		} catch (e) {
			console.error('Search failed', e);
		} finally {
			if (run === searchRun) searching = false;
		}
	}

	function onQueryInput() {
		clearTimeout(searchTimer);
		if (!query.trim()) return clearResults();
		if (query.trim().length >= 2) searchTimer = setTimeout(runSearch, 400);
	}

	function onOptionChange() {
		searched = '';
		if (query.trim()) runSearch();
	}

	function showHit(n: number) {
		const hit = allHits[n];
		if (!hit) return;
		hitAt = n;
		panel = null;
		chromeHidden = false;
		viewer?.showHit(hit.cfi)?.catch?.(console.error);
	}

	function stepHit(by: number) {
		if (!hitCount) return;
		showHit((hitAt + by + hitCount) % hitCount);
	}

	async function openSearch() {
		panel = 'search';
		await tick();
		searchInput?.focus();
		searchInput?.select();
	}

	const t = $derived(THEMES[settings.theme]);
	const pct = $derived(Math.round(fraction * 100));
	const bookHref = $derived(`${base}/book/${data.id}`);

	// ---- saving the place ------------------------------------------------------
	let lastCfi: string | null = null;
	let saveTimer: ReturnType<typeof setTimeout> | undefined;

	async function save(cfi: string, keepalive = false) {
		if (!book?.can_save) return;
		const local = readLocal(book.book_id, book.format);
		saveState = 'saving';
		try {
			await reader.save(
				book.book_id,
				{ format: book.format, cfi, ...(typeof local?.fraction === 'number' ? { fraction: Math.min(Math.max(local.fraction, 0), 1) } : {}) },
				keepalive
			);
			const now = readLocal(book.book_id, book.format);
			if (now?.cfi === cfi) writeLocal(book.book_id, book.format, { ...now, synced: true });
			saveState = 'saved';
		} catch (e) {
			console.warn('Saving the place failed', e);
			saveState = 'offline';
		}
	}

	function flush() {
		if (!book || !lastCfi || readLocal(book.book_id, book.format)?.synced) return;
		clearTimeout(saveTimer);
		save(lastCfi, true);
	}

	function onRelocate(d: RelocateDetail) {
		fraction = d.fraction ?? 0;
		chapter = d.tocItem?.label?.trim() ?? '';
		currentHref = d.tocItem?.href ?? null;
		pageLabel = pageLabelText(d.pageItem?.label);
		if (!d.cfi || !book) return;
		const cfi = d.cfi;
		lastCfi = cfi;
		writeLocal(book.book_id, book.format, { cfi, fraction: d.fraction, t: Date.now(), synced: false });
		clearTimeout(saveTimer);
		saveTimer = setTimeout(() => save(cfi), 1500);
	}

	function onReady(b: FoliateBook) {
		tools.load();
		if (book && COMICS.has(book.format)) labelComicPages(b.toc);
		toc = b.toc ?? [];
		dir = b.dir === 'rtl' ? 'rtl' : 'ltr';
		ready = true;
		offer = otherPlace(book?.start, openAt, localAtOpen);
		const n = offer ? null : startNote(book?.start, openAt);
		if (n) tools.say(n);
	}

	// ---- input -----------------------------------------------------------------
	function onKey(e: KeyboardEvent) {
		if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'f' && ready) {
			e.preventDefault();
			openSearch();
			return;
		}
		if ((e.target as Element | null)?.closest?.('input, textarea, select')) return;
		switch (e.key) {
			case 'ArrowLeft':
			case 'PageUp':
			case 'h':
				viewer?.prev();
				break;
			case 'ArrowRight':
			case 'PageDown':
			case ' ':
			case 'l':
				viewer?.next();
				break;
			case '/':
				if (!ready) return;
				openSearch();
				break;
			case 'Escape':
				if (panel) panel = null;
				else if (!tools.dismiss()) return;
				break;
			default:
				return;
		}
		e.preventDefault();
	}

	function toggleFullscreen() {
		if (document.fullscreenElement) document.exitFullscreen?.();
		else document.documentElement.requestFullscreen?.().catch(() => {});
	}

	function placeLine(p: { source: ReaderPlace['source']; device?: string; at?: string | null }, f: number | undefined) {
		const name = placeName(p);
		const where = f === undefined ? '' : ` · ${Math.round(f * 1000) / 10}%`;
		const ago = savedAgo(p.at);
		return `${name.charAt(0).toUpperCase()}${name.slice(1)}${where}${ago ? ` · ${ago}` : ''}`;
	}

	function takeOffer() {
		const o = offer;
		offer = null;
		if (!o) return;
		if (o.cfi) viewer?.goTo(o.cfi)?.catch?.(console.error);
		else if (typeof placeFraction(o) === 'number') viewer?.goToFraction(Math.min(placeFraction(o)!, 0.999));
	}

	function jump(href?: string) {
		if (href) viewer?.goTo(href)?.catch?.(console.error);
		panel = null;
	}

	onMount(() => {
		const onVis = () => document.visibilityState === 'hidden' && flush();
		const onFs = () => (fullscreen = !!document.fullscreenElement);
		document.addEventListener('visibilitychange', onVis);
		document.addEventListener('fullscreenchange', onFs);
		window.addEventListener('pagehide', flush);
		return () => {
			flush();
			document.removeEventListener('visibilitychange', onVis);
			document.removeEventListener('fullscreenchange', onFs);
			window.removeEventListener('pagehide', flush);
		};
	});

	$effect(() => (settings.keepAwake ? keepAwake() : undefined));
	$effect(() => (ready && book ? untrack(() => timeReading(book, () => fraction)) : undefined));

	// The browser bar follows the page too (one theme-color meta, owned by app.html).
	$effect(() => {
		setThemeColor(t.bg);
		return () => setThemeColor();
	});

	const chromeVars = $derived(chromeColors(settings.theme));
</script>

<svelte:head>
	<title>{book ? `${book.title} · Reader` : 'Reader'}</title>
</svelte:head>

<svelte:window onkeydown={onKey} />

{#snippet tocList(items: TocItem[], depth: number)}
	<ul class="flex flex-col">
		{#each items as item, i (item.href ?? i)}
			<li>
				<button
					type="button"
					class="toc-item group relative flex w-full items-baseline rounded-lg py-2 pr-3 text-left text-[0.95rem] leading-snug transition-colors hover:bg-surface-2 {currentHref ===
					item.href
						? 'text-fg'
						: 'text-muted'}"
					style="padding-left:{0.9 + depth * 1}rem"
					aria-current={currentHref === item.href ? 'location' : undefined}
					onclick={() => jump(item.href)}
				>
					{#if currentHref === item.href}<span class="absolute top-1.5 bottom-1.5 left-0 w-1 rounded-full bg-accent" aria-hidden="true"></span>{/if}
					<span class={depth === 0 ? 'font-text' : 'text-sm'}>{item.label?.trim() || 'Untitled'}</span>
				</button>
				{#if item.subitems?.length}{@render tocList(item.subitems, depth + 1)}{/if}
			</li>
		{/each}
	</ul>
{/snippet}

<div class="reader fixed inset-0 grid grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)_auto] bg-bg text-fg" style={chromeVars} class:chrome-hidden={chromeHidden}>
	<!-- Top bar -->
	<header class="bar top-bar flex items-center gap-1 border-b border-line/60 px-2 sm:gap-2 sm:px-3">
		<a href={bookHref} class="icon-btn" aria-label="Back to the book" title="Back to the book"><Icon name="chevron_left" size={20} /></a>
		<button type="button" class="icon-btn" aria-label="Contents" title="Contents" aria-expanded={panel === 'toc'} onclick={() => (panel = panel === 'toc' ? null : 'toc')} disabled={!ready}>
			<Icon name="menu" size={19} />
		</button>
		<div class="min-w-0 flex-1 px-1 text-center">
			<div class="truncate font-serif text-[1.15rem] leading-tight italic">{book?.title ?? 'Reader'}</div>
			{#if book?.authors.length}<div class="truncate text-[0.7rem] tracking-wide text-subtle">{book.authors.join(', ')}</div>{/if}
		</div>
		<button type="button" class="icon-btn" aria-label="Search in the book" title="Search in the book" aria-expanded={panel === 'search'} onclick={() => (panel === 'search' ? (panel = null) : openSearch())} disabled={!ready}>
			<Icon name="search" size={18} />
		</button>
		<button type="button" class="icon-btn" aria-label="Text and layout" title="Text and layout" aria-expanded={panel === 'settings'} onclick={() => (panel = panel === 'settings' ? null : 'settings')}>
			<Icon name="type" size={19} />
		</button>
		<span class="contents max-sm:hidden">
			<button type="button" class="icon-btn" aria-label={fullscreen ? 'Leave full screen' : 'Full screen'} title={fullscreen ? 'Leave full screen' : 'Full screen'} onclick={toggleFullscreen}>
				<Icon name={fullscreen ? 'minimize' : 'maximize'} size={18} />
			</button>
		</span>
	</header>

	<!-- The book -->
	<main class="relative min-h-0">
		{#if book && !failed}
			{#key `${book.book_id}-${book.format}`}
			<FoliateView
				bind:this={viewer}
				url={book.file_url}
				{openAt}
				{settings}
				onready={onReady}
				onrelocate={onRelocate}
				marks={tools.marks}
				onmark={(m, y) => {
					tools.open(m, y);
					chromeHidden = false;
				}}
				onerror={(e) => {
					console.error(e);
					failed = true;
				}}
				ontap={onTap}
				onselect={(s) => tools.select(s)}
				selectable={book.can_save && !COMICS.has(book.format)}
				onkey={onKey}
			/>
			{/key}
			{#if ready}
				<button type="button" class="tap-zone left-0" aria-label="Previous page" onclick={() => viewer?.prev()}></button>
				<button type="button" class="tap-zone right-0" aria-label="Next page" onclick={() => viewer?.next()}></button>
			{/if}
		{/if}

		{#if book && !ready && !failed}
			<div class="absolute inset-0 grid place-items-center" aria-live="polite">
				<div class="flex flex-col items-center gap-4">
					<div class="loader-shelf flex items-end gap-1" aria-hidden="true">
						{#each [0, 1, 2, 3, 4] as i (i)}<span style="animation-delay:{i * 0.12}s"></span>{/each}
					</div>
					<p class="text-sm text-muted">Opening <span class="font-serif text-base italic">{book.title}</span></p>
				</div>
			</div>
		{/if}

		{#if !book || failed}
			<div class="absolute inset-0 grid place-items-center p-6">
				<div class="max-w-md text-center">
					<p class="eyebrow mb-2">{failed ? 'Could not open the book' : data.error?.status === 404 ? 'Not found' : 'Not available here'}</p>
					<h1 class="mb-3 font-serif text-3xl">{book?.title ?? 'This book can’t be read here'}</h1>
					<p class="mb-6 text-sm text-muted">
						{failed ? 'The file may be damaged or protected with DRM.' : (data.error?.message ?? 'Something went wrong.')}
					</p>
					<div class="flex flex-wrap justify-center gap-2">
						<a class="btn-primary" href={bookHref}>Back to the book</a>
					</div>
				</div>
			</div>
		{/if}

		{#if offer && book && book.start.source !== 'none'}
			{@const start = book.start as ReaderPlace}
			{@const offerAt = placeFraction(offer, localAtOpen)}
			<div
				class="offer absolute top-3 left-1/2 z-20 w-[min(26rem,calc(100%-1.5rem))] -translate-x-1/2 rounded-2xl border border-line bg-surface p-4 text-fg shadow-card"
				role="dialog"
				aria-labelledby="offer-title"
			>
				<p id="offer-title" class="mb-2 text-sm font-medium">Your places in this book differ</p>
				<dl class="mb-3 grid gap-1.5 text-xs">
					<div class="flex gap-2">
						<dt class="w-16 shrink-0 text-muted">Opened at</dt>
						<dd>{placeLine(start, placeFraction(book.start, localAtOpen))}</dd>
					</div>
					<div class="flex gap-2">
						<dt class="w-16 shrink-0 text-muted">Also saved</dt>
						<dd>{placeLine(offer, offerAt)}</dd>
					</div>
				</dl>
				<div class="flex flex-wrap justify-end gap-2">
					<button type="button" class="btn-ghost text-sm" onclick={() => (offer = null)}>Stay here</button>
					<button type="button" class="btn-primary text-sm" onclick={takeOffer}>{offerAt === undefined ? 'Go there' : `Go to ${Math.round(offerAt * 1000) / 10}%`}</button>
				</div>
			</div>
		{/if}

		<HighlightTools {tools} covered={!!panel} />

		{#if searched && hitAt >= 0 && panel !== 'search'}
			<div class="hit-bar absolute top-3 left-1/2 z-20 flex -translate-x-1/2 items-center gap-0.5 rounded-full border border-line bg-surface py-1 pr-1 pl-3 text-xs text-fg shadow-card" role="toolbar" aria-label="Search results">
				<button type="button" class="mr-1 max-w-52 truncate text-left hover:text-accent" title="Show all results" onclick={openSearch}>
					<span class="tabular-nums">{hitAt + 1} of {hitCount}</span> · <span class="italic">“{searched}”</span>
				</button>
				<button type="button" class="icon-btn small" aria-label="Previous result" onclick={() => stepHit(-1)}><Icon name="chevron_left" size={16} /></button>
				<button type="button" class="icon-btn small" aria-label="Next result" onclick={() => stepHit(1)}><Icon name="chevron_right" size={16} /></button>
				<button type="button" class="icon-btn small" aria-label="End search" onclick={() => { query = ''; clearResults(); }}><Icon name="x" size={15} /></button>
			</div>
		{/if}
	</main>

	<!-- Progress plank -->
	<footer class="bar bottom-bar flex items-center gap-3 px-3 sm:gap-4 sm:px-5">
		<span class="hidden max-w-[30%] truncate text-xs text-muted sm:block" title={chapter}>{chapter}</span>
		<input
			class="plank-range min-w-0 flex-1"
			type="range"
			min="0"
			max="1"
			step="any"
			value={fraction}
			{dir}
			style="--p:{fraction * 100}%"
			aria-label="Position in the book"
			aria-valuetext="{pct}%"
			disabled={!ready}
			onchange={(e) => viewer?.goToFraction(parseFloat((e.currentTarget as HTMLInputElement).value))}
		/>
		<span class="shrink-0 text-xs text-muted tabular-nums" title={saveState === 'offline' ? 'Saved in this browser; will sync when the server answers' : undefined}>
			{#if pageLabel}p. {pageLabel} · {/if}{pct}%{#if saveState === 'offline'}<span class="ml-1 text-danger">·</span>{/if}
		</span>
	</footer>

	<!-- Panels -->
	{#if panel}
		<button type="button" class="scrim fixed inset-0 z-30 bg-black/45" aria-label="Close panel" onclick={() => (panel = null)}></button>
	{/if}
	<aside
		class="panel thin-scroll fixed top-0 bottom-0 left-0 z-40 flex w-[min(22rem,88vw)] flex-col overflow-y-auto border-r border-line bg-surface shadow-card"
		class:open={panel === 'toc'}
		aria-hidden={panel !== 'toc'}
		inert={panel !== 'toc'}
		aria-label="Contents"
	>
		<div class="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface px-4 py-3">
			<div>
				<p class="eyebrow">Contents</p>
				<p class="line-clamp-1 font-serif text-lg italic">{book?.title}</p>
			</div>
			<button type="button" class="icon-btn" aria-label="Close contents" onclick={() => (panel = null)}><Icon name="x" size={18} /></button>
		</div>
		<nav class="px-2 py-2">
			{#if toc.length}{@render tocList(toc, 0)}{:else}<p class="px-3 py-4 text-sm text-subtle">This book has no table of contents.</p>{/if}
		</nav>
	</aside>
	<aside
		class="panel panel-right fixed top-0 right-0 bottom-0 z-40 flex w-[min(24rem,100vw)] flex-col border-l border-line bg-surface shadow-card"
		class:open={panel === 'search'}
		aria-hidden={panel !== 'search'}
		inert={panel !== 'search'}
		aria-label="Search in the book"
	>
		<div class="border-b border-line px-4 pt-3 pb-3">
			<div class="mb-2 flex items-center justify-between">
				<p class="eyebrow">Search in the book</p>
				<button type="button" class="icon-btn" aria-label="Close search" onclick={() => (panel = null)}><Icon name="x" size={18} /></button>
			</div>
			<form
				role="search"
				onsubmit={(e) => {
					e.preventDefault();
					// Enter again on the same words steps through the matches.
					if (query.trim() === searched && !searching && hitCount) stepHit(1);
					else runSearch();
				}}
			>
				<label class="search-field flex items-center gap-2 rounded-xl border border-line bg-surface-2 px-3 focus-within:border-accent">
					<Icon name="search" size={16} />
					<input
						bind:this={searchInput}
						bind:value={query}
						oninput={onQueryInput}
						type="search"
						enterkeyhint="search"
						autocomplete="off"
						spellcheck="false"
						placeholder="Words or a phrase"
						aria-label="Search for"
						class="min-w-0 flex-1 bg-transparent py-2.5 text-[0.95rem] outline-none placeholder:text-subtle"
					/>
				</label>
				<div class="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
					<label class="flex items-center gap-1.5"><input type="checkbox" bind:checked={matchCase} onchange={onOptionChange} class="accent-[var(--cwa-accent)]" /> Match case</label>
					<label class="flex items-center gap-1.5"><input type="checkbox" bind:checked={wholeWords} onchange={onOptionChange} class="accent-[var(--cwa-accent)]" /> Whole words</label>
				</div>
			</form>
		</div>
		<div class="search-status relative px-4 py-2 text-xs text-muted" aria-live="polite">
			{#if searching}
				<span class="tabular-nums">Searching… {Math.round(searchProgress * 100)}% · {hitCount} found</span>
				<span class="absolute bottom-0 left-0 h-0.5 bg-accent transition-[width]" style="width:{searchProgress * 100}%" aria-hidden="true"></span>
			{:else if searched}
				{hitCount === 0 ? `No matches for “${searched}”` : `${hitCount} ${hitCount === 1 ? 'match' : 'matches'} in ${groups.length} ${groups.length === 1 ? 'section' : 'sections'}`}
			{:else}
				Press Enter to search. Ctrl+F or / opens this panel.
			{/if}
		</div>
		<div class="thin-scroll min-h-0 flex-1 overflow-y-auto px-2 pb-4">
			{#each groups as g, gi (gi)}
				<section class="mb-1">
					<h3 class="sticky top-0 z-10 bg-surface px-3 pt-3 pb-1 font-serif text-sm text-subtle italic">{g.label}</h3>
					<ul>
						{#each g.hits as hit (hit.n)}
							<li>
								<button
									type="button"
									class="hit w-full rounded-lg px-3 py-2 text-left text-sm leading-snug text-muted transition-colors hover:bg-surface-2"
									class:current={hit.n === hitAt}
									aria-current={hit.n === hitAt ? 'true' : undefined}
									onclick={() => showHit(hit.n)}
								>{hit.excerpt.pre}<mark>{hit.excerpt.match}</mark>{hit.excerpt.post}</button>
							</li>
						{/each}
					</ul>
				</section>
			{/each}
		</div>
	</aside>
	<aside
		class="panel panel-right thin-scroll fixed top-0 right-0 bottom-0 z-40 flex w-[min(22rem,92vw)] flex-col overflow-y-auto border-l border-line bg-surface shadow-card"
		class:open={panel === 'settings'}
		aria-hidden={panel !== 'settings'}
		inert={panel !== 'settings'}
		aria-label="Text and layout"
	>
		<div class="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface px-4 py-3">
			<p class="eyebrow">Text and layout</p>
			<button type="button" class="icon-btn" aria-label="Close text and layout" onclick={() => (panel = null)}><Icon name="x" size={18} /></button>
		</div>
		<div class="px-4 py-5"><ReaderSettings bind:settings /></div>
	</aside>
</div>
