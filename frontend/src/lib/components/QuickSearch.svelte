<script lang="ts">
	import { afterNavigate, goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { search, type QuickBook, type QuickEntity, type QuickKind, type QuickSearch } from '$api';
	import Icon, { type IconName } from '$lib/components/Icon.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import { highlight } from '$lib/highlight';
	import { colorsFor } from '$lib/spines';
	import { switchLibrary } from '$lib/state/library';
	import { session } from '$lib/state/session.svelte';
	import { wiki, wikiPath } from '$lib/state/wiki.svelte';
	import { searchWiki, wikiDocs, wikiTerms, type WikiHit } from '$lib/wiki/search';
	import {
		pageEntries,
		pageFields,
		settingEntries,
		settingFields,
		shelfEntries,
		type PageEntry,
		type SettingEntry,
		type ShelfEntry
	} from '$lib/search/entries';
	import { COMMANDS, REMOTE_SCOPES, matchCommands, parseQuery, rank, tokens, type Command, type Scope } from '$lib/search/query';
	import { findTarget, reveal } from '$lib/search/reveal';
	import { pages as indexedPages, settings as indexedSettings } from 'virtual:search-index';
	import { inSentence } from '$lib/i18n';

	let {
		autofocus = false,
		asked = { text: '', n: 0 },
		onclose
	}: { autofocus?: boolean; /** Text to put in the bar, from elsewhere in the app. */ asked?: { text: string; n: number }; onclose?: () => void } = $props();

	const uid = $props.id();
	const listId = `${uid}-results`;

	let value = $state(page.url.pathname === `${base}/search` ? (page.url.searchParams.get('q') ?? '') : '');
	let open = $state(false);
	let activeId = $state<string | null>(null);
	let input: HTMLInputElement | undefined = $state();
	let root: HTMLElement | undefined = $state();

	$effect(() => {
		if (autofocus) input?.focus();
	});
	$effect(() => {
		if (!asked.n) return;
		value = asked.text;
		if (input?.offsetParent == null) return;
		input.focus();
		open = true;
	});
	afterNavigate(({ to }) => {
		if (to?.url.pathname === `${base}/search`) value = to.url.searchParams.get('q') ?? '';
	});

	// ---- what may be searched ---------------------------------------------------------
	const user = $derived(session.user);
	const SIDEBAR_FOR: Partial<Record<Scope, 'author' | 'series' | 'category' | 'publisher'>> = {
		authors: 'author',
		series: 'series',
		tags: 'category',
		publishers: 'publisher'
	};
	const available = $derived(
		COMMANDS.filter((c) => {
			const bit = SIDEBAR_FOR[c.scope];
			if (bit) return user?.sidebar[bit] ?? true;
			if (c.scope === 'shelves') return session.shelves.length + session.magicShelves.length > 0;
			if (c.scope === 'settings') return session.loggedIn;
			if (c.scope === 'get') return !!user?.features?.download_sources;
			return true;
		})
	);
	const parsed = $derived(parseQuery(value, available));
	const term = $derived(parsed.mode === 'commands' ? '' : parsed.term);
	const scope = $derived<Scope | null>(parsed.mode === 'scoped' ? parsed.command.scope : null);
	const wants = (s: Scope) => available.some((c) => c.scope === s) && (scope === null || scope === s);
	// Highlight what ranking matched: plural-free, so "formats" lights up "format".
	const words = $derived((scope === 'wiki' ? wikiTerms(term) : tokens(term)).filter((w) => w.length >= 2));

	// ---- local index: pages, settings, shelves ----------------------------------------
	const pageIndex = $derived(pageEntries(indexedPages, user));
	const settingIndex = $derived(settingEntries(indexedSettings, user));
	const shelfIndex = $derived(shelfEntries(session.shelves, session.magicShelves));

	// ---- the wiki: comes with the app, read in when a search starts --------------------
	const wikiIndex = $derived(wiki.pages ? wikiDocs(wiki.pages) : []);
	$effect(() => {
		if (open && value.trim() && !wiki.pages) wiki.loadPages().catch(() => {});
	});

	// ---- server: books, authors, series, tags, publishers ------------------------------
	const remoteKinds = $derived(
		parsed.mode === 'commands' ? [] : (REMOTE_SCOPES.filter((k) => wants(k)) as QuickKind[])
	);
	const limit = $derived(scope ? 20 : 5);
	const remoteKey = $derived(term && remoteKinds.length ? `${session.libraryId ?? ''}|${remoteKinds.join(',')}|${limit}|${term}` : '');
	let remote = $state<{ key: string; data: QuickSearch | null; error: boolean }>({ key: '', data: null, error: false });
	const loading = $derived(remoteKey !== '' && remote.key !== remoteKey);

	$effect(() => {
		const key = remoteKey;
		if (!key) return;
		const kinds = remoteKinds;
		const q = term;
		const max = limit;
		const controller = new AbortController();
		// Wait for a pause in typing; a newer key aborts this request.
		const timer = setTimeout(() => {
			search
				.quick(q, kinds, max, { signal: controller.signal })
				.then((data) => (remote = { key, data, error: false }))
				.catch(() => {
					if (!controller.signal.aborted) remote = { key, data: null, error: true };
				});
		}, 140);
		return () => {
			clearTimeout(timer);
			controller.abort();
		};
	});
	// Stale results stay up (dimmed) while the next ones load, so the list doesn't jump.
	const shown = $derived(remoteKey ? remote.data : null);

	// ---- results ----------------------------------------------------------------------
	type Option =
		| { id: string; kind: 'command'; command: Command }
		| { id: string; kind: 'book'; href: string; book: QuickBook }
		| { id: string; kind: 'entity'; href: string; entity: QuickEntity; icon: IconName }
		| { id: string; kind: 'shelf'; href: string; shelf: ShelfEntry }
		| { id: string; kind: 'setting'; href: string; setting: SettingEntry }
		| { id: string; kind: 'page'; href: string; page: PageEntry }
		| { id: string; kind: 'wiki'; href: string; hit: WikiHit }
		| { id: string; kind: 'all'; href: string }
		| { id: string; kind: 'get'; href: string };
	type Group = { id: string; label: string; options: Option[]; note?: string; more?: { href: string; label: string } };

	const ENTITY: Record<Exclude<QuickKind, 'books'>, { label: string; icon: IconName }> = {
		authors: { label: 'Authors', icon: 'feather' },
		series: { label: 'Series', icon: 'layers' },
		tags: { label: 'Tags', icon: 'tag' },
		publishers: { label: 'Publishers', icon: 'building' }
	};

	const cap = (n: number) => (scope ? 40 : n);

	const groups = $derived.by((): Group[] => {
		if (parsed.mode === 'commands') {
			const cmds = matchCommands(parsed.partial, available);
			return [{ id: 'commands', label: 'Search only…', options: cmds.map((c) => ({ id: `${uid}-cmd-${c.name}`, kind: 'command', command: c })) }];
		}
		const out: Group[] = [];
		const browsing = !term; // "/settings " with nothing typed yet lists what there is

		if (wants('books') && shown?.books?.items.length) {
			const b = shown.books;
			out.push({
				id: 'books',
				label: 'Books',
				options: b.items.map((book) => ({ id: `${uid}-book-${book.id}`, kind: 'book', href: `/book/${book.id}`, book })),
				more: b.total > b.items.length ? { href: `/search?q=${encodeURIComponent(term)}`, label: `All ${b.total.toLocaleString()} books` } : undefined
			});
		}
		for (const kind of ['authors', 'series'] as const) entityGroup(kind, out);
		if (wants('shelves')) {
			const list = browsing ? shelfIndex : rank(shelfIndex, term, (s) => [{ text: s.name, weight: 10 }]);
			if (list.length)
				out.push({
					id: 'shelves',
					label: 'Shelves',
					options: list.slice(0, cap(3)).map((shelf) => ({
						id: `${uid}-shelf-${shelf.magic ? 'm' : 's'}${shelf.id}`,
						kind: 'shelf',
						href: shelf.magic ? `/magic-shelves/${shelf.id}` : `/shelves/${shelf.id}`,
						shelf
					}))
				});
		}
		for (const kind of ['tags', 'publishers'] as const) entityGroup(kind, out);
		if (wants('settings')) {
			// With nothing typed, list the sections; each opens its page at that section.
			const list = browsing ? settingIndex.filter((s) => s.section === '') : rank(settingIndex, term, settingFields);
			if (list.length)
				out.push({
					id: 'settings',
					label: 'Settings',
					options: list.slice(0, cap(4)).map((setting, i) => ({
						id: `${uid}-set-${i}`,
						kind: 'setting',
						href: setting.path + setting.hash,
						setting
					})),
					note: !scope && list.length > 4 ? `${list.length - 4} more: /settings ${term}` : undefined
				});
		}
		if (wants('pages')) {
			const list = browsing ? pageIndex : rank(pageIndex, term, pageFields);
			if (list.length)
				out.push({
					id: 'pages',
					label: 'Pages',
					options: list.slice(0, cap(3)).map((p) => ({ id: `${uid}-page-${p.path}`, kind: 'page', href: p.path, page: p }))
				});
		}
		if (wants('wiki')) {
			// With nothing typed, its pages; across everything, only headings, so books stay on top.
			const list = browsing
				? wikiIndex.filter((d) => d.id === '').map((d) => ({ ...d, excerpt: d.text }))
				: scope || term.length > 2
					? searchWiki(wikiIndex, term, { titlesOnly: scope === null, limit: browsing || scope ? 40 : 3 })
					: [];
			if (list.length)
				out.push({
					id: 'wiki',
					label: 'Wiki',
					options: list.map((hit) => ({ id: `${uid}-wiki-${hit.slug}-${hit.id}`, kind: 'wiki', href: wikiPath(hit), hit })),
					note: scope ? undefined : `More in the wiki: /wiki ${term}`
				});
		}
		if (term && (scope === null || scope === 'books'))
			out.push({ id: 'all', label: '', options: [{ id: `${uid}-all`, kind: 'all', href: `/search?q=${encodeURIComponent(term)}` }] });
		// Download sources are only searched when picked: never per keystroke.
		if (term && wants('get'))
			out.push({ id: 'get', label: '', options: [{ id: `${uid}-get`, kind: 'get', href: `/search/sources?q=${encodeURIComponent(term)}` }] });
		return out;
	});

	function entityGroup(kind: Exclude<QuickKind, 'books'>, out: Group[]) {
		const data = shown?.[kind];
		if (!wants(kind) || !data?.items.length) return;
		const { label, icon } = ENTITY[kind];
		out.push({
			id: kind,
			label,
			options: data.items.slice(0, cap(3)).map((entity) => ({
				id: `${uid}-${kind}-${entity.id}`,
				kind: 'entity',
				href: `/browse/${kind}/${entity.id}`,
				entity,
				icon
			})),
			note: data.total > Math.min(data.items.length, cap(3)) ? `${data.total.toLocaleString()} found${scope ? '' : `: /${kind} ${term}`}` : undefined
		});
	}

	const options = $derived(groups.flatMap((g) => g.options));
	// Filters and scoped lists preselect their first row, so Enter picks it; plain
	// searches don't, so Enter still runs the full book search.
	const preselect = $derived(parsed.mode === 'commands' || (scope !== null && scope !== 'books'));
	const activeIndex = $derived.by(() => {
		const i = options.findIndex((o) => o.id === activeId);
		if (i !== -1) return i;
		return preselect && options.length ? 0 : -1;
	});
	const active = $derived(activeIndex === -1 ? null : options[activeIndex]);
	const resultCount = $derived(options.filter((o) => o.kind !== 'all' && o.kind !== 'get').length);
	const empty = $derived(parsed.mode !== 'commands' && scope !== 'get' && !!term && !loading && resultCount === 0);
	// Nothing in this library: does All books have it?
	let everywhere = $state<{ key: string; total: number } | null>(null);
	$effect(() => {
		if (!empty || !session.library || !remoteKinds.includes('books')) return;
		const key = remoteKey;
		const controller = new AbortController();
		search
			.quick(term, ['books'], 1, { signal: controller.signal, wholeLibrary: true })
			.then((r) => (everywhere = { key, total: r.books?.total ?? 0 }))
			.catch(() => {}); // only a hint
		return () => controller.abort();
	});
	const elsewhere = $derived(everywhere?.key === remoteKey ? everywhere.total : 0);
	const showPanel = $derived(open && value.trim() !== '');

	$effect(() => {
		if (!active) return;
		document.getElementById(active.id)?.scrollIntoView({ block: 'nearest' });
	});

	// ---- actions ----------------------------------------------------------------------
	function close() {
		open = false;
		activeId = null;
	}

	function chooseCommand(c: Command) {
		value = `/${c.name} `;
		activeId = null;
		open = true;
		input?.focus();
	}

	async function activate(option: Option) {
		if (option.kind === 'command') return chooseCommand(option.command);
		close();
		if (option.kind !== 'all') value = '';
		input?.blur();
		onclose?.();
		// The wiki opens beside the page, so nobody loses their place (or unsaved settings).
		if (option.kind === 'wiki' && !page.route.id?.startsWith('/(app)/wiki')) {
			wiki.open(`${option.hit.slug}#${option.hit.id}`, input);
			return;
		}
		await goto(`${base}${option.href}`);
		const label = findTarget(new URL(option.href, 'http://x').hash);
		if (label) reveal(label);
	}

	function submitAll() {
		const q = term;
		if (!q) return;
		close();
		input?.blur();
		onclose?.();
		goto(`${base}/search?q=${encodeURIComponent(q)}`);
	}

	function move(step: number) {
		if (!options.length) return;
		open = true;
		const from = activeIndex === -1 ? (step > 0 ? -1 : options.length) : activeIndex;
		activeId = options[(from + step + options.length) % options.length].id;
	}

	function onkeydown(event: KeyboardEvent) {
		if (event.isComposing) return;
		switch (event.key) {
			case 'ArrowDown':
				event.preventDefault();
				move(1);
				break;
			case 'ArrowUp':
				event.preventDefault();
				move(-1);
				break;
			case 'Enter':
				event.preventDefault();
				if (showPanel && active) activate(active);
				else if (parsed.mode === 'all' || scope === 'books') submitAll();
				break;
			case 'Tab':
				// Tab completes a filter, like a shell.
				if (showPanel && active?.kind === 'command') {
					event.preventDefault();
					chooseCommand(active.command);
				}
				break;
			case 'Escape':
				if (showPanel) {
					event.preventDefault();
					close();
				} else if (value) {
					event.preventDefault();
					value = '';
				} else {
					input?.blur();
					onclose?.();
				}
				break;
		}
	}

	function onclick(event: MouseEvent, option: Option) {
		// Let modified clicks open a new tab as links normally do.
		if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
		event.preventDefault();
		activate(option);
	}

	function onfocusout(event: FocusEvent) {
		if (!root?.contains(event.relatedTarget as Node | null)) close();
	}

	const parts = (text: string) => highlight(text, words);
	const ICON_FOR_PAGE: Record<string, IconName> = {
		Browse: 'library',
		Reading: 'bookmark',
		Settings: 'sliders',
		Administration: 'sliders',
		'Your account': 'user',
		Library: 'library'
	};
</script>

{#snippet marked(text: string)}
	{#each parts(text) as p, i (i)}{#if p.hit}<mark class="bg-transparent text-accent">{p.text}</mark>{:else}{p.text}{/if}{/each}
{/snippet}

<div class="relative w-full" bind:this={root} {onfocusout}>
	<form role="search" onsubmit={(e) => { e.preventDefault(); submitAll(); }}>
		<Icon name="search" size={17} class="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2 text-subtle" />
		<input
			bind:this={input}
			type="search"
			bind:value
			oninput={() => {
				open = true;
				activeId = null;
			}}
			onfocus={() => (open = true)}
			{onkeydown}
			placeholder="Search books, settings, the wiki…"
			aria-label="Search the library, shelves, settings and the wiki. Type / to search only one kind."
			role="combobox"
			aria-autocomplete="list"
			aria-expanded={showPanel}
			aria-controls={listId}
			aria-activedescendant={showPanel && active ? active.id : undefined}
			autocomplete="off"
			spellcheck="false"
			class="input min-h-11 rounded-full border-line bg-surface pr-10 pl-11 text-[0.95rem]"
		/>
		{#if !value}
			<kbd class="pointer-events-none absolute top-1/2 right-4 hidden -translate-y-1/2 rounded border border-line px-1.5 text-xs text-subtle sm:block">/</kbd>
		{/if}
	</form>

	{#if showPanel}
		<div
			class="search-panel thin-scroll absolute inset-x-0 top-full z-40 mt-2 max-h-[min(72vh,40rem)] overflow-y-auto rounded-card border border-line bg-surface shadow-card"
		>
			{#if scope}
				<p class="flex items-center gap-2 border-b border-line px-4 py-2 text-xs text-subtle">
					Searching <span class="rounded-full bg-accent-soft px-2 py-0.5 font-mono text-accent">/{parsed.mode === 'scoped' ? parsed.command.name : ''}</span> only
				</p>
			{/if}

			<div aria-live="polite" class="text-sm">
				{#if scope === 'wiki' && !wiki.pages}
					<p class="px-4 pt-3 pb-1 {wiki.failed ? 'text-danger' : 'text-muted'}">{wiki.failed ? "The wiki didn't load. Is CWA running?" : 'Opening the wiki…'}</p>
				{:else if loading && !resultCount}
					<p class="flex items-center gap-2 px-4 pt-3 pb-1 text-muted">
						<span class="size-3 animate-spin rounded-full border-2 border-accent border-t-transparent" aria-hidden="true"></span>
						Searching the shelves…
					</p>
				{:else if remote.error && remote.key === remoteKey && !resultCount}
					<p class="px-4 pt-3 pb-1 text-danger">Search isn't answering right now. Press Enter for the full search.</p>
				{:else if empty}
					<p class="px-4 pt-3 pb-1 text-muted">Nothing {scope === 'wiki' ? 'in the wiki' : session.library?.kind === 'own' ? 'in your library' : session.library ? `in ${session.library.name}` : 'on the shelves'} for “{term}”.{#if elsewhere && scope !== 'wiki'}
						<button type="button" class="text-accent hover:underline" onclick={() => switchLibrary('all')}>{session.everyBook}: {elsewhere.toLocaleString()}</button>{/if}</p>
				{/if}
			</div>
			<ul id={listId} role="listbox" aria-label="Search results" class="py-1.5">
				{#each groups as group (group.id)}
					{#if group.label}
						<li role="presentation" class="eyebrow flex items-baseline gap-2 px-4 pt-3 pb-1">
							{group.label}
							{#if group.more}<a href="{base}{group.more.href}" tabindex="-1" class="ml-auto tracking-normal normal-case hover:text-accent" onmousedown={(e) => e.preventDefault()}>{group.more.label}</a>{/if}
						</li>
					{/if}
					{#each group.options as option (option.id)}
						{@const isActive = active?.id === option.id}
						<li role="presentation">
							<a
								id={option.id}
								role="option"
								aria-selected={isActive}
								tabindex="-1"
								href={option.kind === 'command' ? undefined : `${base}${option.href}`}
								onmousedown={(e) => e.preventDefault()}
								onclick={(e) => onclick(e, option)}
								onmousemove={() => (activeId = option.id)}
								class="mx-1.5 flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border-l-2 px-3 py-1.5 text-sm transition-colors {isActive ? 'border-accent bg-surface-2' : 'border-transparent'} {loading && option.kind !== 'command' ? 'opacity-80' : ''}"
							>
								{#if option.kind === 'command'}
									<span class="w-28 shrink-0 font-mono text-accent">/{option.command.name}</span>
									<span class="min-w-0 truncate text-muted">{option.command.hint}</span>
									{#if isActive}<kbd class="ml-auto hidden shrink-0 rounded border border-line px-1.5 text-[0.7rem] text-subtle sm:block">Tab</kbd>{/if}
								{:else if option.kind === 'book'}
									{@const [spine] = colorsFor(option.book.id, option.book.title)}
									{#if option.book.cover_url}
										<img src={option.book.cover_url} alt="" loading="lazy" class="h-11 w-[1.85rem] shrink-0 rounded-[2px] object-cover shadow-sm" />
									{:else}
										<span class="h-11 w-[1.85rem] shrink-0 rounded-[2px]" style="background:{spine}" aria-hidden="true"></span>
									{/if}
									<span class="min-w-0 flex-1">
										<span class="block truncate font-serif text-[1.05rem] leading-tight">{@render marked(option.book.title)}</span>
										<span class="block truncate text-xs text-subtle">
											{@render marked(option.book.authors.join(', '))}{#if option.book.series}{' · '}{option.book.series} {option.book.series_index ?? ''}{/if}
										</span>
									</span>
								{:else if option.kind === 'entity'}
									<Icon name={option.icon} size={16} class="shrink-0 text-subtle" />
									<span class="min-w-0 flex-1 truncate">{@render marked(option.entity.name)}</span>
									<span class="shrink-0 text-xs text-subtle tabular-nums">{option.entity.count}</span>
								{:else if option.kind === 'shelf'}
									{@const [color] = colorsFor(option.shelf.id, option.shelf.name)}
									{#if option.shelf.magic}
										<span class="grid w-4 shrink-0 place-items-center text-accent"><MagicShelfIcon icon={option.shelf.icon} size={15} /></span>
									{:else}
										<span class="grid w-4 shrink-0 place-items-center" aria-hidden="true"><span class="h-[18px] w-2 rounded-[2px]" style="background:{color}"></span></span>
									{/if}
									<span class="min-w-0 flex-1 truncate">{@render marked(option.shelf.name)}</span>
									{#if option.shelf.magic}<span class="shrink-0 text-xs text-subtle">Magic</span>{/if}
									{#if option.shelf.count !== null}<span class="shrink-0 text-xs text-subtle tabular-nums">{option.shelf.count}</span>{/if}
								{:else if option.kind === 'setting'}
									<Icon name="sliders" size={16} class="mt-0.5 shrink-0 self-start text-subtle" />
									<span class="min-w-0 flex-1">
										<span class="block truncate">{@render marked(option.setting.label)}</span>
										<span class="block truncate text-xs text-subtle">
											{option.setting.page}{#if option.setting.section}{' › '}{option.setting.section}{/if}
										</span>
										{#if option.setting.description}
											<span class="block truncate text-xs text-muted">{@render marked(option.setting.description)}</span>
										{/if}
									</span>
								{:else if option.kind === 'wiki'}
									<Icon name="book_open" size={16} class="mt-0.5 shrink-0 self-start text-subtle" />
									<span class="min-w-0 flex-1">
										<span class="block truncate">{@render marked(option.hit.title)}</span>
										<span class="block truncate text-xs text-subtle">{option.hit.group}{#if option.hit.id}{' › '}{option.hit.page}{/if}</span>
										{#if scope === 'wiki' && option.hit.excerpt}
											<span class="line-clamp-2 text-xs text-muted">{@render marked(option.hit.excerpt)}</span>
										{/if}
									</span>
								{:else if option.kind === 'page'}
									<Icon name={ICON_FOR_PAGE[option.page.hint] ?? 'file'} size={16} class="shrink-0 text-subtle" />
									<span class="min-w-0 flex-1 truncate">{@render marked(option.page.title)}</span>
									<span class="shrink-0 text-xs text-subtle">{option.page.hint}</span>
								{:else if option.kind === 'get'}
									<Icon name="download" size={16} class="shrink-0 text-accent" />
									<span class="min-w-0 flex-1 truncate">Find <span class="text-accent">“{term}”</span> in download sources</span>
									{#if scope === 'get' && !active}<kbd class="hidden shrink-0 rounded border border-line px-1.5 text-[0.7rem] text-subtle sm:block">Enter</kbd>{/if}
								{:else}
									<Icon name="search" size={16} class="shrink-0 text-accent" />
									<span class="min-w-0 flex-1 truncate">Search all books for <span class="text-accent">“{term}”</span></span>
									{#if !active}<kbd class="hidden shrink-0 rounded border border-line px-1.5 text-[0.7rem] text-subtle sm:block">Enter</kbd>{/if}
								{/if}
							</a>
						</li>
					{/each}
					{#if group.note}
						<li role="presentation" class="px-5 pb-1 text-xs text-subtle">{group.note}</li>
					{/if}
				{/each}
			</ul>

			{#if parsed.mode === 'commands' && !options.length}
				<p class="px-4 pb-3 text-sm text-muted">No filter called <span class="font-mono text-accent">/{parsed.partial}</span>. Try one of {available.map((c) => `/${c.name}`).join(', ')}.</p>
			{:else if scope && !term && !options.length}
				<p class="px-4 pb-3 text-sm text-muted">Type a name to search {parsed.mode === 'scoped' ? inSentence(parsed.command.label) : ''}.</p>
			{/if}

			<p class="hidden items-center gap-3 border-t border-line px-4 py-2 text-[0.7rem] text-subtle sm:flex">
				<span><kbd class="rounded border border-line px-1">↑</kbd> <kbd class="rounded border border-line px-1">↓</kbd> move</span>
				<span><kbd class="rounded border border-line px-1">Enter</kbd> open</span>
				<span><kbd class="rounded border border-line px-1">Esc</kbd> close</span>
				<span class="ml-auto"><kbd class="rounded border border-line px-1">/</kbd> filters</span>
			</p>
		</div>
	{/if}
</div>
