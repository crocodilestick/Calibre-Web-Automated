<script lang="ts">
	// PDFs: PDF.js draws the pages in a frame, everything around them is the reader's own.
	// The place is a page ("page:12"), kept by PlaceKeeper.
	import { onMount, tick, untrack } from 'svelte';
	import '$lib/reader/reader.css';
	import { base } from '$app/paths';
	import type { ReaderBook } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import HighlightTools from '$lib/components/reader/HighlightTools.svelte';
	import PdfPages from '$lib/components/reader/PdfPages.svelte';
	import PdfSettingsPanel from '$lib/components/reader/PdfSettings.svelte';
	import TouchSelection, { type Picked } from '$lib/components/reader/TouchSelection.svelte';
	import { Highlighter } from '$lib/reader/highlighter.svelte';
	import { PlaceKeeper, placeNumber } from '$lib/reader/keeper.svelte';
	import { timeReading } from '$lib/reader/reading-time';
	import { readPlace } from '$lib/reader/pdf-text';
	import { PdfView, lastBeside, loadPdfSettings, savePdfSettings, type PdfFit, type PdfHit, type PdfOutlineItem, type PdfSearchState, type PdfSettings } from '$lib/reader/pdf';
	import { THEMES, chromeColors, loadSettings, saveSettings, setNightGround, type ReaderTheme } from '$lib/reader/settings';
	import { keepAwake } from '$lib/reader/wake-lock';
	import { paletteGround, setThemeColor, theme as appTheme } from '$lib/state/theme.svelte';
	setNightGround(paletteGround(appTheme.palette));

	let { book }: { book: ReaderBook } = $props();

	const keeper = untrack(() => new PlaceKeeper(book));
	let frame = $state<HTMLIFrameElement>();
	let view = $state.raw<PdfView | null>(null);
	let ready = $state(false);
	/** The viewer is asking for the file's password, so nothing may cover it. */
	let asking = $state(false);
	let failed = $state(false);
	let page = $state(0);
	let pages = $state(0);
	let scale = $state(1);
	let settings = $state<PdfSettings>(loadPdfSettings());
	// Shared with the book reader.
	let awake = $state(loadSettings(appTheme.choice).keepAwake);
	let panel = $state<'toc' | 'search' | 'settings' | null>(null);
	let chromeHidden = $state(false);
	let fullscreen = $state(false);

	// Around a page in its own colours the bars follow the app.
	const around: ReaderTheme = $derived(settings.page !== 'original' ? settings.page : appTheme.choice === 'light' ? 'paper' : 'night');
	const bookHref = $derived(`${base}/book/${book.book_id}`);

	$effect(() => savePdfSettings(settings));
	$effect(() => (awake ? keepAwake() : undefined));
	$effect(() => view?.paint(settings.page, around));
	$effect(() => {
		setThemeColor(THEMES[around].bg);
		return () => setThemeColor();
	});

	function setAwake(on: boolean) {
		awake = on;
		saveSettings({ ...loadSettings(appTheme.choice), keepAwake: on });
	}

	// ---- the viewer ------------------------------------------------------------
	function attach() {
		if (!frame || view) return;
		view = PdfView.attach(frame, {
			onready: opened,
			onpage: (n) => {
				page = n;
				keeper.note(`page:${n}`, lastBeside(n, pages, settings) / pages);
			},
			onscale: (s) => (scale = s),
			onsearch: (s) => (found = s),
			onpassword: () => (asking = true),
			onerror: (e) => {
				console.error('PDF:', e);
				failed = true;
			},
			onkey: onFrameKey,
			ontap: onTap,
			onmark: (mark, y) => {
				if (touch?.active()) return false;
				tools.open(mark, frame!.getBoundingClientRect().top + y);
				chromeHidden = false;
				return true;
			},
			onselect: (s) => {
				const f = frame!.getBoundingClientRect();
				tools.select(s && { ...s, box: { left: s.box.left + f.left, right: s.box.right + f.left, top: s.box.top + f.top, bottom: s.box.bottom + f.top } });
			},
			onmoved: () => touch?.moved()
		});
		if (!view) failed = true;
	}

	function opened(count: number) {
		pages = count;
		view!.apply(settings);
		view!.fit(settings.fit);
		const { place, fraction } = keeper.start();
		const at = placeNumber(place, 'page') ?? (fraction ? Math.round(fraction * count) : 1);
		view!.goTo(at);
		page = view!.page;
		asking = false;
		ready = true;
		if (!panel) view!.focus();
		loadContents();
		tools.load();
		if (!book.can_save) return;
		const byFinger = matchMedia('(pointer: coarse)').matches;
		view!.watchWords(byFinger);
		if (byFinger) touch?.watch(view!.document, null);
	}

	function change(next: PdfSettings) {
		const turned = next.flow !== settings.flow;
		// One page at a time is read whole; a long scroll at the width that suits the window.
		if (turned) next = { ...next, fit: next.flow === 'paginated' ? 'page-fit' : 'auto' };
		settings = next;
		const at = page;
		view?.apply(next);
		if (turned) view?.fit(next.fit);
		view?.goTo(at);
	}

	function fit(value: PdfFit) {
		settings = { ...settings, fit: value };
		view?.fit(value);
	}

	// ---- highlights ------------------------------------------------------------
	let area = $state<HTMLElement>()!;
	let touch = $state<TouchSelection<null>>();
	const tools = new Highlighter({
		book: () => book,
		where: (s) => {
			const n = readPlace(s.cfi)?.first ?? page;
			return { chapter: chapterOn(n), fraction: n / pages };
		},
		clearSelection
	});
	$effect(() => view?.mark(tools.marks));

	function clearSelection() {
		touch?.clear();
		view?.clearSelection();
		tools.select(null);
	}

	function onPick(picked: Picked<null>) {
		const words = view?.describe(picked.range);
		if (!words) return clearSelection();
		tools.select({ ...words, box: picked.box, touch: true });
	}

	/** Taps by finger show or hide the bars; at the sides of a single page they turn it. */
	function onTap(at: number, byFinger: boolean) {
		if (touch?.active()) return clearSelection();
		const edge = Math.min(0.16, 80 / window.innerWidth);
		if (settings.flow === 'paginated' && at < edge) view?.prev();
		else if (settings.flow === 'paginated' && at > 1 - edge) view?.next();
		else if (byFinger) chromeHidden = !chromeHidden;
	}

	// ---- contents --------------------------------------------------------------
	interface Entry {
		item: PdfOutlineItem;
		depth: number;
		page: number | null;
	}
	let toc = $state<Entry[]>([]);
	let tocTab = $state<'contents' | 'pages'>('contents');
	/** The last entry that starts on this page or before it. */
	const entryOn = (n: number) => toc.reduce((best, e, i) => (e.page !== null && e.page <= n && (best < 0 || e.page >= toc[best].page!) ? i : best), -1);
	const chapterOn = (n: number) => toc[entryOn(n)]?.item.title.trim() ?? '';
	const here = $derived(entryOn(page));
	const chapter = $derived(chapterOn(page));

	async function loadContents() {
		const v = view!;
		const list: Entry[] = [];
		const walk = (items: PdfOutlineItem[], depth: number) => {
			for (const item of items) {
				list.push({ item, depth, page: null });
				if (item.items?.length) walk(item.items, depth + 1);
			}
		};
		try {
			walk(await v.outline(), 0);
		} catch (e) {
			console.warn('No contents', e);
		}
		toc = list;
		if (!list.length) tocTab = 'pages';
		const at = await Promise.all(list.map((e) => v.pageOf(e.item.dest)));
		if (view === v) toc = list.map((e, i) => ({ ...e, page: at[i] }));
	}

	function follow(item: PdfOutlineItem) {
		view?.follow(item);
		panel = null;
	}

	// ---- search ----------------------------------------------------------------
	const NONE: PdfSearchState = { groups: [], count: 0, progress: 0, done: true };
	/** A page of "the" is no use as a list; the arrows still reach every match. */
	const MAX_LISTED = 500;
	let query = $state('');
	let matchCase = $state(false);
	let wholeWords = $state(false);
	let found = $state.raw<PdfSearchState>(NONE);
	/** The query the shown results are for. */
	let searched = $state('');
	/** The match last jumped to, -1 for none. */
	let hitAt = $state(-1);
	let searchInput = $state<HTMLInputElement>();
	let searchTimer: ReturnType<typeof setTimeout> | undefined;
	const searching = $derived(!!searched && !found.done);
	const listed = $derived(found.groups.filter((g) => g.hits[0].n < MAX_LISTED));

	function clearResults() {
		clearTimeout(searchTimer);
		view?.clearSearch();
		found = NONE;
		searched = '';
		hitAt = -1;
	}

	function runSearch() {
		clearTimeout(searchTimer);
		const q = query.trim();
		if (!q) return clearResults();
		if (!view || q === searched) return;
		found = { ...NONE, done: false };
		searched = q;
		hitAt = -1;
		view.search(q, { matchCase, wholeWords });
	}

	function onQueryInput() {
		clearTimeout(searchTimer);
		if (!query.trim()) return clearResults();
		if (query.trim().length >= 2) searchTimer = setTimeout(runSearch, 400);
	}

	function onOptionChange() {
		searched = '';
		runSearch();
	}

	function showHit(hit: PdfHit | undefined) {
		if (!hit) return;
		hitAt = hit.n;
		panel = null;
		chromeHidden = false;
		view?.showHit(hit);
	}

	function stepHit(by: number) {
		if (!found.count) return;
		// The first step starts from the page on screen.
		const ahead = found.groups.find((g) => g.page >= page - 1)?.hits[0].n ?? 0;
		const n = hitAt < 0 ? ahead : (hitAt + by + found.count) % found.count;
		showHit(found.groups.findLast((g) => g.hits[0].n <= n)?.hits.find((h) => h.n === n));
	}

	async function openSearch() {
		panel = 'search';
		chromeHidden = false;
		await tick();
		searchInput?.focus();
		searchInput?.select();
	}

	// ---- input -----------------------------------------------------------------
	/** Keys that mean the same in the page and in the bars. */
	function shortcut(e: KeyboardEvent): boolean {
		const ctrl = (e.ctrlKey || e.metaKey) && !e.altKey;
		const key = e.key.toLowerCase();
		if (ctrl && key === 'f') openSearch();
		else if (ctrl && key === 'g') stepHit(e.shiftKey ? -1 : 1);
		else if (ctrl && key === 's') save();
		else if (e.ctrlKey || e.metaKey || e.altKey) return false;
		else if (typing(e)) return false;
		else if (key === '/') openSearch();
		else if (key === 'escape' && !panel && tools.dismiss()) {
			// Done.
		} else if (key === 'escape' && (panel || chromeHidden)) {
			panel = null;
			chromeHidden = false;
		} else return false;
		return true;
	}

	const typing = (e: KeyboardEvent) => !!(e.target as Element | null)?.closest?.('input, textarea, select, [contenteditable]');

	function onFrameKey(e: KeyboardEvent): boolean {
		if (!ready) return false;
		// PDF.js opens the sidebar that is hidden here.
		return shortcut(e) || e.key === 'F4';
	}

	function onKey(e: KeyboardEvent) {
		if (!ready) return;
		if (e.key === 'Escape' && panel) panel = null;
		else if (shortcut(e)) {
			// Done.
		} else if (typing(e) || panel || e.ctrlKey || e.metaKey || e.altKey) return;
		else if (e.key === 'ArrowLeft' || e.key === 'PageUp') view?.prev();
		else if (e.key === 'ArrowRight' || e.key === 'PageDown') view?.next();
		else return;
		e.preventDefault();
	}

	function goToTyped(e: Event) {
		const box = e.currentTarget as HTMLInputElement;
		const n = parseInt(box.value, 10);
		if (n) view?.goTo(n);
		box.value = String(view?.page ?? page);
	}

	/** The library's file, unless a form in it was filled in here. */
	function save() {
		if (!book.can_download) return;
		if (view?.changed) return view.save();
		const a = document.createElement('a');
		a.href = `${base}/download/${book.book_id}/pdf`;
		a.download = '';
		a.click();
	}

	function toggleFullscreen() {
		if (document.fullscreenElement) document.exitFullscreen?.();
		else document.documentElement.requestFullscreen?.().catch(() => {});
	}

	onMount(() => {
		const onVis = () => document.visibilityState === 'hidden' && keeper.flush();
		const onFs = () => (fullscreen = !!document.fullscreenElement);
		document.addEventListener('visibilitychange', onVis);
		document.addEventListener('fullscreenchange', onFs);
		window.addEventListener('pagehide', keeper.flush);
		return () => {
			keeper.flush();
			view?.destroy();
			clearTimeout(searchTimer);
			document.removeEventListener('visibilitychange', onVis);
			document.removeEventListener('fullscreenchange', onFs);
			window.removeEventListener('pagehide', keeper.flush);
		};
	});

	$effect(() => untrack(() => timeReading(book, () => keeper.fraction)));
</script>

<svelte:head><title>{book.title} · Reader</title></svelte:head>
<svelte:window onkeydown={onKey} />

<div class="reader fixed inset-0 grid grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)_auto] bg-bg text-fg" style={chromeColors(around)} class:chrome-hidden={chromeHidden}>
	<header class="bar top-bar flex items-center gap-1 border-b border-line/60 px-2 sm:gap-2 sm:px-3">
		<a href={bookHref} class="icon-btn" aria-label="Back to the book" title="Back to the book"><Icon name="chevron_left" size={20} /></a>
		<button type="button" class="icon-btn" aria-label="Contents" title="Contents" aria-expanded={panel === 'toc'} onclick={() => (panel = panel === 'toc' ? null : 'toc')} disabled={!ready}>
			<Icon name="menu" size={19} />
		</button>
		<div class="min-w-0 flex-1 px-1 text-center">
			<div class="truncate font-serif text-[1.15rem] leading-tight italic">{book.title}</div>
			{#if book.authors.length}<div class="truncate text-[0.7rem] tracking-wide text-subtle">{book.authors.join(', ')}</div>{/if}
		</div>
		<div class="flex items-center max-md:hidden" role="group" aria-label="Zoom">
			<button type="button" class="icon-btn" aria-label="Zoom out" title="Zoom out" onclick={() => view?.zoom(-1)} disabled={!ready}><Icon name="minus" size={18} /></button>
			<span class="w-11 text-center text-xs text-muted tabular-nums">{Math.round(scale * 100)}%</span>
			<button type="button" class="icon-btn" aria-label="Zoom in" title="Zoom in" onclick={() => view?.zoom(1)} disabled={!ready}><Icon name="plus" size={18} /></button>
		</div>
		<button type="button" class="icon-btn" aria-label="Search in the book" title="Search in the book" aria-expanded={panel === 'search'} onclick={() => (panel === 'search' ? (panel = null) : openSearch())} disabled={!ready}>
			<Icon name="search" size={18} />
		</button>
		<button type="button" class="icon-btn" aria-label="Page and layout" title="Page and layout" aria-expanded={panel === 'settings'} onclick={() => (panel = panel === 'settings' ? null : 'settings')} disabled={!ready}>
			<Icon name="sliders" size={18} />
		</button>
		<span class="contents max-sm:hidden">
			<button type="button" class="icon-btn" aria-label={fullscreen ? 'Leave full screen' : 'Full screen'} title={fullscreen ? 'Leave full screen' : 'Full screen'} onclick={toggleFullscreen}>
				<Icon name={fullscreen ? 'minimize' : 'maximize'} size={18} />
			</button>
		</span>
	</header>

	<main bind:this={area} class="relative min-h-0">
		{#if !failed}
			<iframe bind:this={frame} src={book.file_url} title={book.title} class="h-full w-full border-0" class:opacity-0={!ready && !asking} allow="fullscreen" onload={attach}></iframe>
		{/if}
		{#if failed}
			<div class="absolute inset-0 grid place-items-center p-6">
				<div class="max-w-md text-center">
					<p class="eyebrow mb-2">Could not open the book</p>
					<h1 class="mb-3 font-serif text-3xl">{book.title}</h1>
					<p class="mb-6 text-sm text-muted">The file may be damaged.</p>
					<a class="btn-primary" href={bookHref}>Back to the book</a>
				</div>
			</div>
		{:else if !ready && !asking}
			<div class="pointer-events-none absolute inset-0 grid place-items-center" aria-live="polite">
				<div class="flex flex-col items-center gap-4">
					<div class="loader-shelf flex items-end gap-1" aria-hidden="true">
						{#each [0, 1, 2, 3, 4] as i (i)}<span style="animation-delay:{i * 0.12}s"></span>{/each}
					</div>
					<p class="text-sm text-muted">Opening <span class="font-serif text-base italic">{book.title}</span></p>
				</div>
			</div>
		{/if}
		{#if view}
			<TouchSelection
				bind:this={touch}
				host={area}
				dark={THEMES[around].dark && settings.page !== 'original'}
				turn={settings.flow === 'paginated' ? (side) => (side < 0 ? view?.prev() : view?.next()) : undefined}
				wordAt={(_, x, y) => view?.wordAt(x, y) ?? null}
				rectsOf={(range) => view?.boxesOf(range) ?? []}
				ongrow={() => tools.select(null)}
				onpick={onPick}
				onlost={clearSelection}
			/>
		{/if}
		<HighlightTools {tools} covered={!!panel} />
		{#if searched && hitAt >= 0 && panel !== 'search'}
			<div class="absolute top-3 left-1/2 z-20 flex -translate-x-1/2 items-center gap-0.5 rounded-full border border-line bg-surface py-1 pr-1 pl-3 text-xs text-fg shadow-card" role="toolbar" aria-label="Search results">
				<button type="button" class="mr-1 max-w-52 truncate text-left hover:text-accent" title="Show all results" onclick={openSearch}>
					<span class="tabular-nums">{hitAt + 1} of {found.count}</span> · <span class="italic">“{searched}”</span>
				</button>
				<button type="button" class="icon-btn small" aria-label="Previous result" onclick={() => stepHit(-1)}><Icon name="chevron_left" size={16} /></button>
				<button type="button" class="icon-btn small" aria-label="Next result" onclick={() => stepHit(1)}><Icon name="chevron_right" size={16} /></button>
				<button type="button" class="icon-btn small" aria-label="End search" onclick={() => { query = ''; clearResults(); }}><Icon name="x" size={15} /></button>
			</div>
		{/if}
	</main>

	<footer class="bar bottom-bar flex items-center gap-3 px-3 sm:gap-4 sm:px-5">
		<span class="hidden max-w-[30%] truncate text-xs text-muted sm:block" title={chapter}>{chapter}</span>
		<input
			class="plank-range min-w-0 flex-1"
			type="range"
			min="1"
			max={Math.max(pages, 1)}
			step="1"
			value={page}
			style="--p:{pages > 1 ? ((page - 1) / (pages - 1)) * 100 : 100}%"
			aria-label="Position in the book"
			aria-valuetext="{page} / {pages}"
			disabled={!ready}
			onchange={(e) => view?.goTo(e.currentTarget.valueAsNumber)}
		/>
		<span class="flex shrink-0 items-center gap-1 text-xs text-muted tabular-nums" title={keeper.offline ? 'Saved in this browser; will sync when the server answers' : undefined}>
			<input class="page-box" type="text" inputmode="numeric" aria-label="Page" value={page || ''} disabled={!ready} onfocus={(e) => e.currentTarget.select()} onchange={goToTyped} style="width:{Math.max(String(pages).length, 2) + 1.5}ch" />
			<span>/ {pages || '…'}</span>{#if keeper.offline}<span class="text-danger">·</span>{/if}
		</span>
	</footer>

	{#if panel}
		<button type="button" class="scrim fixed inset-0 z-30 bg-black/45" aria-label="Close panel" onclick={() => (panel = null)}></button>
	{/if}
	<aside
		class="panel fixed top-0 bottom-0 left-0 z-40 flex w-[min(22rem,88vw)] flex-col border-r border-line bg-surface shadow-card"
		class:open={panel === 'toc'}
		aria-hidden={panel !== 'toc'}
		inert={panel !== 'toc'}
		aria-label="Contents"
	>
		<div class="flex items-center justify-between border-b border-line px-4 py-3">
			<div class="flex gap-4" role="tablist">
				<button type="button" role="tab" class="tab eyebrow" aria-selected={tocTab === 'contents'} onclick={() => (tocTab = 'contents')}>Contents</button>
				<button type="button" role="tab" class="tab eyebrow" aria-selected={tocTab === 'pages'} onclick={() => (tocTab = 'pages')}>Pages</button>
			</div>
			<button type="button" class="icon-btn" aria-label="Close contents" onclick={() => (panel = null)}><Icon name="x" size={18} /></button>
		</div>
		<div class="thin-scroll min-h-0 flex-1 overflow-y-auto px-2 py-2">
			{#if tocTab === 'pages'}
				{#if panel === 'toc' && view}
					<PdfPages {view} {pages} current={page} onpick={(n) => { view?.goTo(n); panel = null; }} />
				{/if}
			{:else}
				<ul class="flex flex-col">
					{#each toc as entry, i (i)}
						<li>
							<button
								type="button"
								class="relative flex w-full items-baseline gap-3 rounded-lg py-2 pr-3 text-left text-[0.95rem] leading-snug transition-colors hover:bg-surface-2 {i === here ? 'text-fg' : 'text-muted'}"
								style="padding-left:{0.9 + Math.min(entry.depth, 6)}rem"
								aria-current={i === here ? 'location' : undefined}
								onclick={() => follow(entry.item)}
							>
								{#if i === here}<span class="absolute top-1.5 bottom-1.5 left-0 w-1 rounded-full bg-accent" aria-hidden="true"></span>{/if}
								<span class="min-w-0 flex-1 {entry.depth === 0 ? 'font-text' : 'text-sm'}">{entry.item.title.trim() || 'Untitled'}</span>
								{#if entry.page}<span class="text-xs text-subtle tabular-nums">{entry.page}</span>{/if}
							</button>
						</li>
					{:else}
						<li class="px-3 py-4 text-sm text-subtle">This book has no table of contents.</li>
					{/each}
				</ul>
			{/if}
		</div>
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
					if (query.trim() === searched && found.count) stepHit(1);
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
		<div class="relative px-4 py-2 text-xs text-muted" aria-live="polite">
			{#if searching}
				<span class="tabular-nums">Searching… {Math.round(found.progress * 100)}% · {found.count} found</span>
				<span class="absolute bottom-0 left-0 h-0.5 bg-accent transition-[width]" style="width:{found.progress * 100}%" aria-hidden="true"></span>
			{:else if searched && !found.count}
				No matches for “{searched}”. Scanned pages have no text to search.
			{:else if searched}
				{found.count === 1 ? '1 match' : `${found.count} matches`}
			{:else}
				Press Enter to search. Ctrl+F or / opens this panel.
			{/if}
		</div>
		<div class="thin-scroll min-h-0 flex-1 overflow-y-auto px-2 pb-4">
			{#each listed as g (g.page)}
				<section class="mb-1">
					<h3 class="sticky top-0 z-10 bg-surface px-3 pt-3 pb-1 font-serif text-sm text-subtle italic">Page {g.page + 1}</h3>
					<ul>
						{#each g.hits as hit (hit.index)}
							<li>
								<button
									type="button"
									class="hit w-full rounded-lg px-3 py-2 text-left text-sm leading-snug text-muted transition-colors hover:bg-surface-2"
									class:current={hit.n === hitAt}
									aria-current={hit.n === hitAt ? 'true' : undefined}
									onclick={() => showHit(hit)}
								>{hit.pre}<mark>{hit.match}</mark>{hit.post}</button>
							</li>
						{/each}
					</ul>
				</section>
			{/each}
			{#if listed.length < found.groups.length}<p class="px-3 py-3 text-xs text-subtle">There are more matches than fit here. Add a word to narrow them down.</p>{/if}
		</div>
	</aside>
	<aside
		class="panel panel-right thin-scroll fixed top-0 right-0 bottom-0 z-40 flex w-[min(22rem,92vw)] flex-col overflow-y-auto border-l border-line bg-surface shadow-card"
		class:open={panel === 'settings'}
		aria-hidden={panel !== 'settings'}
		inert={panel !== 'settings'}
		aria-label="Page and layout"
	>
		<div class="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface px-4 py-3">
			<p class="eyebrow">Page and layout</p>
			<button type="button" class="icon-btn" aria-label="Close page and layout" onclick={() => (panel = null)}><Icon name="x" size={18} /></button>
		</div>
		<div class="px-4 py-5">
			<PdfSettingsPanel
				{settings}
				{scale}
				{awake}
				canDownload={book.can_download}
				onchange={change}
				onfit={fit}
				onzoom={(by) => view?.zoom(by)}
				onrotate={() => view?.rotate()}
				onawake={setAwake}
				onsave={save}
				onprint={() => {
					panel = null;
					view?.print();
				}}
			/>
		</div>
	</aside>
</div>

<style>
	.page-box {
		border: 1px solid var(--cwa-line);
		border-radius: 0.4rem;
		background: transparent;
		padding: 0.15rem 0.25rem;
		text-align: right;
		color: var(--cwa-fg);
	}
	.page-box:focus-visible {
		border-color: var(--cwa-accent);
		outline: none;
	}
	.tab {
		padding: 0.35rem 0;
		border-bottom: 2px solid transparent;
		opacity: 0.6;
	}
	.tab[aria-selected='true'] {
		border-color: var(--cwa-accent);
		opacity: 1;
	}
</style>
