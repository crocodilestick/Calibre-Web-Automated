<script lang="ts" module>
	/** What applying a result (or one field of it) asks the edit form to change. */
	export interface MetadataPatch {
		title?: string;
		authors?: string[];
		series?: string;
		series_index?: string;
		tags?: string[];
		publisher?: string;
		pubdate?: string;
		languages?: string[];
		/** 0-10, like the form. */
		rating?: number;
		description?: string;
		/** Merged into the existing identifiers by type. */
		identifiers?: Record<string, string>;
		cover_url?: string;
	}
</script>

<script lang="ts">
	import { fitVisibleScreen } from '$lib/visible-screen';
	import { htmlText } from '$lib/html-text';
	import { base } from '$app/paths';
	import Cover from '$lib/components/Cover.svelte';
	import { metadata, type MetadataProvider, type MetadataResult } from '$lib/api/metadata';
	import { isTicked, loadSkipped, rememberTick } from '$lib/metadata-skip';
	import { session } from '$lib/state/session.svelte';

	let {
		open = $bindable(false),
		initialQuery,
		currentCover = null,
		language = null,
		onapply
	}: {
		open?: boolean;
		initialQuery: string;
		/** Full-size URL of the book's cover now, to compare fetched covers against. */
		currentCover?: string | null;
		/** The book's first language code, so store-based providers search the right store. */
		language?: string | null;
		onapply: (patch: MetadataPatch, label: string) => void;
	} = $props();

	let dialog = $state<HTMLDialogElement>();
	let query = $state('');
	let providers = $state<MetadataProvider[] | null>(null);
	let providersError = $state('');
	let toggling = $state<string | null>(null);

	let searching = $state(false);
	let searchError = $state('');
	let results = $state<MetadataResult[] | null>(null);
	let failed = $state<string[]>([]);
	let blocked = $state<string[]>([]);
	let asked = $state(0);
	/** `${result}:${field}` keys the user ticked or unticked on this search. */
	let unticked = $state<Record<string, boolean>>({});
	// #649: fields left unticked last time start unticked.
	let skipped = $state<Set<string>>(loadSkipped());
	let applied = $state<Set<number>>(new Set());
	/** Pixel sizes of the fetched covers, and of the current one, once they load. */
	let sizes = $state<Record<number, { w: number; h: number }>>({});
	let currentSize = $state<{ w: number; h: number } | null>(null);

	$effect(() => {
		currentSize = null;
		if (!currentCover) return;
		const img = new Image();
		img.onload = () => (currentSize = { w: img.naturalWidth, h: img.naturalHeight });
		img.src = currentCover;
	});

	// Admins manage sources (built-in switches, community providers) on Settings > Metadata.
	// It opens in a new tab so unsaved edits here survive; coming back reloads the chips.
	const canManage = $derived(session.can('admin'));
	let managing = false;
	function onFocus() {
		if (managing && open) {
			managing = false;
			loadProviders();
		}
	}

	const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			if (!query) query = initialQuery;
			dialog.showModal();
			if (!providers) loadProviders();
		} else if (!open && dialog.open) dialog.close();
	});

	$effect(() => (open && dialog ? fitVisibleScreen(dialog) : undefined));

	async function loadProviders() {
		providersError = '';
		try {
			providers = (await metadata.providers()).providers;
		} catch (e) {
			providersError = errorText(e);
		}
	}

	async function toggle(p: MetadataProvider) {
		if (toggling || !p.globally_enabled) return;
		toggling = p.id;
		const next = !p.active;
		p.active = next;
		try {
			await metadata.setProvider(p.id, next);
		} catch (e) {
			p.active = !next;
			providersError = errorText(e);
		} finally {
			toggling = null;
		}
	}

	const usable = $derived((providers ?? []).filter((p) => p.active && p.globally_enabled));
	const providerName = (id: string) => providers?.find((p) => p.id === id)?.name ?? id;

	const blockedText = $derived(`${new Intl.ListFormat('en').format(blocked.map(providerName))} blocked this search. It may work again later.`);

	async function runSearch(e?: Event) {
		e?.preventDefault();
		const q = query.trim();
		if (!q || searching) return;
		searching = true;
		searchError = '';
		unticked = {};
		applied = new Set();
		sizes = {};
		coverFailed = {};
		try {
			const r = await metadata.search(q, providers ? usable.map((p) => p.id) : undefined, language ?? undefined);
			results = r.results;
			failed = r.failed;
			blocked = r.blocked;
			asked = r.providers.length;
		} catch (err) {
			searchError = errorText(err);
		} finally {
			searching = false;
		}
	}

	function normDate(d: string | null): string | null {
		if (!d) return null;
		const s = d.trim();
		if (/^\d{4}$/.test(s)) return `${s}-01-01`;
		if (/^\d{4}-\d{2}$/.test(s)) return `${s}-01`;
		const m = s.match(/^(\d{4}-\d{2}-\d{2})/);
		return m ? m[1] : null;
	}

	interface Row {
		key: string;
		label: string;
		show: string;
		patch: MetadataPatch;
		long?: boolean;
	}

	function rows(r: MetadataResult): Row[] {
		const out: Row[] = [];
		if (r.title) out.push({ key: 'title', label: 'Title', show: r.title, patch: { title: r.title } });
		if (r.authors.length)
			out.push({ key: 'authors', label: 'Authors', show: r.authors.join(' & '), patch: { authors: r.authors } });
		if (r.series)
			out.push({
				key: 'series',
				label: 'Series',
				show: r.series + (r.series_index ? ` #${r.series_index}` : ''),
				patch: { series: r.series, ...(r.series_index ? { series_index: String(r.series_index) } : {}) }
			});
		if (r.tags.length) out.push({ key: 'tags', label: 'Tags', show: r.tags.join(', '), patch: { tags: r.tags } });
		if (r.publisher)
			out.push({ key: 'publisher', label: 'Publisher', show: r.publisher, patch: { publisher: r.publisher } });
		const date = normDate(r.publishedDate);
		if (date) out.push({ key: 'pubdate', label: 'Published', show: r.publishedDate ?? date, patch: { pubdate: date } });
		if (r.languages.length)
			out.push({
				key: 'languages',
				label: 'Languages',
				show: (r.language_names.length ? r.language_names : r.languages).join(', '),
				patch: { languages: r.languages }
			});
		if (r.rating > 0) {
			const ten = Math.max(0, Math.min(10, Math.round(r.rating * 2)));
			out.push({ key: 'rating', label: 'Rating', show: `${(ten / 2).toFixed(1)} ★`, patch: { rating: ten } });
		}
		const ids = Object.entries(r.identifiers);
		if (ids.length)
			out.push({
				key: 'identifiers',
				label: 'Identifiers',
				show: ids.map(([k, v]) => `${k}: ${v}`).join(' · '),
				patch: { identifiers: r.identifiers }
			});
		if (r.description)
			out.push({
				key: 'description',
				label: 'Description',
				show: htmlText(r.description),
				patch: { description: r.description },
				long: true
			});
		return out;
	}

	const allRows = $derived(results ? results.map(rows) : []);
	const ticked = (i: number, key: string) => isTicked(unticked[`${i}:${key}`], skipped, key);
	function tick(i: number, key: string, on: boolean) {
		unticked[`${i}:${key}`] = !on;
		skipped = rememberTick(skipped, key, on);
		applied.delete(i);
		applied = new Set(applied);
	}

	function applySelected(i: number) {
		const r = results?.[i];
		if (!r) return;
		const chosen = allRows[i].filter((row) => ticked(i, row.key));
		const useCover = !!r.cover_url && ticked(i, 'cover');
		if (!chosen.length && !useCover) return;
		const patch: MetadataPatch = Object.assign({}, ...chosen.map((row) => row.patch));
		if (useCover) patch.cover_url = r.cover_url!;
		const names = [...chosen.map((row) => row.label), ...(useCover ? ['Cover'] : [])];
		onapply(patch, names.length > 3 ? `${names.length} fields` : names.join(', '));
		applied = new Set([...applied, i]);
	}

	/** larger / smaller / same than the current cover, by pixel count; null until both are known. */
	function quality(i: number): 'larger' | 'smaller' | 'same' | null {
		const s = sizes[i];
		if (!s) return null;
		if (!currentSize) return 'larger';
		const a = s.w * s.h, b = currentSize.w * currentSize.h;
		return a > b ? 'larger' : a < b ? 'smaller' : 'same';
	}

	function onCoverLoad(i: number, e: Event) {
		const img = e.currentTarget as HTMLImageElement;
		sizes[i] = { w: img.naturalWidth, h: img.naturalHeight };
	}

	/** Results whose cover didn't load: they show the cloth cover, like results without one. */
	let coverFailed = $state<Record<number, boolean>>({});
</script>

<svelte:window onfocus={onFocus} />

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	aria-label="Fetch metadata"
	class="ns m-0 w-full max-w-none flex-col p-0 text-[var(--ns-ink)] backdrop:bg-black/65 open:flex max-sm:top-[var(--visible-top,0px)] max-sm:bottom-auto max-sm:h-[var(--visible-height,100dvh)] max-sm:max-h-none max-sm:border-0 sm:m-auto sm:max-h-[min(48rem,90dvh)] sm:w-[min(54rem,calc(100vw-2rem))] sm:rounded-[0.5rem] sm:border sm:border-[var(--ns-line)]"
>
	<div class="flex min-h-0 flex-1 flex-col">
		<header class="flex items-start justify-between gap-3 border-b border-[var(--ns-line)] px-4 pt-4 pb-3 sm:px-5">
			<div class="min-w-0">
				<p class="ns-eyebrow">Online sources</p>
				<h2 class="ns-title text-3xl">Fetch metadata</h2>
			</div>
			<button class="ns-btn !px-3" type="button" aria-label="Close" onclick={() => (open = false)}>×</button>
		</header>

		<div class="space-y-3 border-b border-[var(--ns-line)] px-4 py-3 sm:px-5">
			<form class="flex gap-2" onsubmit={runSearch}>
				<input class="ns-input min-w-0 max-sm:!text-base" type="search" bind:value={query} placeholder="Title and author, or ISBN" title="Also: hardcover-id:123 for every edition of a Hardcover book, hardcover-edition:456 for one edition" aria-label="Search online sources" />
				<button class="ns-btn ns-btn-brass shrink-0" type="submit" disabled={!query.trim() || searching || (providers != null && !usable.length)}>
					{searching ? 'Searching…' : 'Search'}
				</button>
			</form>
			<div class="flex flex-wrap gap-1.5" role="group" aria-label="Sources">
				{#if providers}
					{#each providers.filter((p) => p.globally_enabled) as p (p.id)}
						<button
							type="button"
							aria-pressed={p.active}
							disabled={toggling === p.id}
							title={p.active ? 'Click to skip this source' : 'Click to search this source'}
							class="rounded-full border px-2.5 py-0.5 text-xs transition disabled:opacity-40 {p.active
								? 'border-[var(--ns-brass)] bg-[var(--ns-brass)] font-semibold text-[var(--ns-brass-ink)]'
								: 'ns-muted border-[var(--ns-line)] hover:border-[var(--ns-ink-3)]'}"
							onclick={() => toggle(p)}>{p.name}</button
						>
					{/each}
					{#if canManage}
						<a
							href="{base}/admin/metadata#community"
							target="_blank"
							rel="noopener"
							class="ns-muted rounded-full border border-dashed border-[var(--ns-line)] px-2.5 py-0.5 text-xs transition hover:border-[var(--ns-ink-3)] hover:text-[var(--ns-ink)]"
							title="Turn sources on or off for everyone, or install more from the community list"
							onclick={() => (managing = true)}>+ Add or remove sources</a
						>
					{/if}
				{:else if !providersError}
					<span class="ns-faint text-xs">Loading sources…</span>
				{/if}
			</div>
			{#if providersError}
				<p class="text-xs text-[var(--ns-danger)]">
					{providersError}
					{#if !providers}<button type="button" class="underline" onclick={loadProviders}>Retry</button>{/if}
				</p>
			{/if}
			{#if providers && !usable.length}<p class="ns-faint text-xs">Turn on at least one source to search.</p>{/if}
		</div>

		<div class="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 py-4 sm:px-5" aria-live="polite" aria-busy={searching}>
			{#if searching}
				<ul class="space-y-3" aria-hidden="true">
					{#each [0, 1, 2] as i (i)}
						<li class="flex animate-pulse gap-3">
							<div class="h-24 w-16 shrink-0 rounded-[2px] bg-[var(--ns-ground-3)]"></div>
							<div class="flex-1 space-y-2 pt-1">
								<div class="h-4 w-2/3 rounded bg-[var(--ns-ground-3)]"></div>
								<div class="h-3 w-1/3 rounded bg-[var(--ns-ground-3)]"></div>
							</div>
						</li>
					{/each}
				</ul>
				<p class="ns-faint mt-4 text-center text-xs">{#if usable.length}Asking {usable.length} source{usable.length === 1 ? '' : 's'}…{:else}Asking the sources…{/if} This can take a few seconds.</p>
			{:else if searchError}
				<p class="ns-note is-error">{searchError}</p>
			{:else if results == null}
				<p class="ns-muted py-10 text-center text-sm">Search the online sources, then pick a match to copy its details into the form.</p>
			{:else if !results.length}
				<p class="ns-muted py-10 text-center text-sm">{asked && failed.length + blocked.length >= asked ? 'No source answered.' : 'No matches. Try fewer words, or just the title.'}</p>
				{#if failed.length}<p class="ns-note is-error mx-auto mb-2 w-fit text-center text-xs">Didn't answer: {failed.map(providerName).join(', ')}</p>{/if}
				{#if blocked.length}<p class="ns-note is-error mx-auto w-fit text-center text-xs">{blockedText}</p>{/if}
			{:else}
				{#if failed.length}<p class="ns-note is-error mb-3 text-xs">Didn't answer: {failed.map(providerName).join(', ')}</p>{/if}
				{#if blocked.length}<p class="ns-note is-error mb-3 text-xs">{blockedText}</p>{/if}
				<ul class="space-y-4">
					{#each results as r, i (i)}
						{@const q = quality(i)}
						<li class="rounded-[0.4rem] border border-[var(--ns-line)] p-3 sm:p-4">
							<div class="flex gap-4">
								<div class="flex w-24 shrink-0 flex-col items-center gap-2 sm:w-28">
									<label class="relative block w-full {r.cover_url ? 'cursor-pointer' : ''}">
										{#if r.cover_url && !coverFailed[i]}
											<img
												src={r.cover_url}
												alt=""
												loading="lazy"
												referrerpolicy="no-referrer"
												onerror={() => (coverFailed[i] = true)}
												onload={(e) => onCoverLoad(i, e)}
												class="aspect-[2/3] w-full rounded-[2px] object-cover ring-1 ring-[var(--ns-line)] transition {ticked(i, 'cover') ? '' : 'opacity-40'}"
											/>
										{:else}
											<Cover src={null} alt="" title={r.title} author={r.authors[0] ?? ''} seed={r.id} />
										{/if}
										{#if r.cover_url}
											<input
												type="checkbox"
												class="absolute top-1.5 right-1.5 size-4 accent-[var(--ns-brass)]"
												checked={ticked(i, 'cover')}
												onchange={(e) => tick(i, 'cover', e.currentTarget.checked)}
												aria-label="Use this cover"
											/>
										{/if}
										{#if sizes[i]}
											<span
												class="absolute right-1 bottom-1 rounded-[3px] px-1.5 py-0.5 text-[0.65rem] font-semibold tabular-nums shadow {q === 'larger'
													? 'bg-[var(--cwa-success)] text-[var(--ns-ground)]'
													: q === 'smaller'
														? 'bg-[var(--ns-danger)] text-white'
														: 'bg-[var(--ns-ground-3)] text-[var(--ns-ink)]'}"
												title={q === 'larger'
													? 'Bigger than the current cover'
													: q === 'smaller'
														? 'Smaller than the current cover'
														: 'Same size as the current cover'}>{sizes[i].w}×{sizes[i].h}</span
											>
										{/if}
									</label>
									<span class="ns-faint text-center text-[0.65rem] tracking-wider uppercase">{r.source.name || providerName(r.provider)}</span>
									{#if r.url}<a class="ns-faint text-[0.65rem] underline" href={r.url} target="_blank" rel="noopener noreferrer">view source</a>{/if}
								</div>
								<div class="min-w-0 flex-1">
									<ul class="space-y-1.5">
										{#each allRows[i] as row (row.key)}
											<li>
												<label class="flex cursor-pointer items-start gap-2.5 text-sm">
													<input
														type="checkbox"
														class="mt-1 size-4 shrink-0 accent-[var(--ns-brass)]"
														checked={ticked(i, row.key)}
														onchange={(e) => tick(i, row.key, e.currentTarget.checked)}
													/>
													<span class="ns-muted w-24 shrink-0 pt-px text-xs tracking-wide uppercase">{row.label}</span>
													<span class="min-w-0 flex-1 break-words {ticked(i, row.key) ? '' : 'opacity-40'} {row.long ? 'line-clamp-6 font-serif leading-relaxed' : ''} {row.key === 'title' ? 'ns-title text-lg leading-tight' : ''}">{row.show}</span>
												</label>
											</li>
										{/each}
									</ul>
									<div class="mt-3 flex items-center gap-3">
										<button type="button" class="ns-btn ns-btn-brass !py-1 text-xs" onclick={() => applySelected(i)}>
											{applied.has(i) ? '✓ Applied' : 'Apply selected'}
										</button>
									</div>
								</div>
							</div>
						</li>
					{/each}
				</ul>
				<p class="ns-faint mt-3 text-xs">Applied fields land in the form; nothing is saved until you press “Save changes”.</p>
			{/if}
		</div>
	</div>
</dialog>
