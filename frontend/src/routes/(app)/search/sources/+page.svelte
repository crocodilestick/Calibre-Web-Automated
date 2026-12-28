<script lang="ts">
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, libraries, sources, type BookDownload, type SourceKind, type SourceResult, type SourceScope } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import LibraryPicker from '$lib/components/LibraryPicker.svelte';
	import RequestTabs from '$lib/components/downloads/RequestTabs.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import FilePicker from '$lib/components/downloads/FilePicker.svelte';
	import NotificationsSection from '$lib/components/settings/NotificationsSection.svelte';
	import AskForm from '$lib/components/downloads/AskForm.svelte';
	import SourceDownloads from '$lib/components/downloads/SourceDownloads.svelte';
	import { colorsFor } from '$lib/spines';
	import { session } from '$lib/state/session.svelte';
	import { cacheKey, rememberMore } from '$lib/state/source-search-cache';

	let { data } = $props();

	let query = $state('');
	let kind = $state<SourceKind>('ebooks');
	let scope = $state<SourceScope>('both');
	let items = $state<SourceResult[]>([]);
	let page = $state(1);
	let hasMore = $state(false);
	let moreError = $state('');
	let loadingMore = $state(false);
	let downloads = $state<BookDownload[]>([]);
	// Follow the URL (new searches, Back) but keep what the user is typing otherwise.
	$effect.pre(() => {
		query = data.q;
		kind = data.kind;
		scope = data.scope;
		items = data.result?.items ?? [];
		page = data.result?.page ?? 1;
		hasMore = data.result?.has_more ?? false;
		moreError = '';
		downloads = data.downloads;
	});

	const enabled = $derived(!!session.user?.features?.download_sources && !!data.source);
	const all = $derived(data.status?.sources ?? []);
	/** No source to search for this user, but they may ask for a book by title. */
	const askOnly = $derived(!!session.user?.features?.book_requests && !data.source);
	const asks = $derived(!!data.status?.needs_approval);
	const current = $derived(all.find((x) => x.id === data.source) ?? null);
	const kinds = $derived(current?.kinds?.length ? current.kinds : (['ebooks'] as SourceKind[]));
	const scopes = $derived(current?.scopes?.length ? current.scopes : (['both'] as SourceScope[]));

	function href(source: string | null, q: string, k: SourceKind, sc: SourceScope) {
		const params = new URLSearchParams();
		if (q) params.set('q', q);
		if (source && all.length > 1) params.set('source', source);
		if (k !== 'ebooks') params.set('kind', k);
		if (sc !== 'both') params.set('scope', sc);
		return `${base}/search/sources${params.size ? `?${params}` : ''}`;
	}

	function submit(event: SubmitEvent) {
		event.preventDefault();
		goto(href(data.source, query.trim(), kind, scope), { keepFocus: true });
	}

	async function more() {
		if (loadingMore) return;
		loadingMore = true;
		try {
			if (!data.source) return;
			const next = await sources.search(data.source, data.q, data.kind, page + 1, data.scope);
			const seen = new Set(items.map((i) => i.id));
			items = [...items, ...next.items.filter((i) => !seen.has(i.id))];
			page += 1;
			hasMore = next.has_more && next.items.length > 0;
			moreError = '';
			if (data.result)
				rememberMore(cacheKey(data.source, data.q, data.kind, data.scope), { ...data.result, items: $state.snapshot(items), page, has_more: hasMore });
		} catch (e) {
			moreError = e instanceof ApiError ? e.message : 'Could not reach the server.';
		} finally {
			loadingMore = false;
		}
	}

	// ---- downloading ------------------------------------------------------------------
	let dialog = $state<HTMLDialogElement>();
	let picked = $state<SourceResult | null>(null);
	let sending = $state(false);
	let sendError = $state<{ code: string; message: string; bookId?: number } | null>(null);
	/** Choosing the file by hand: asked for, or because no file is clearly this book. */
	let choosing = $state(false);
	let fileId = $state('');
	/** Result id -> request made from this page. */
	let requested = $state<Record<string, BookDownload>>({});

	/** Offer "send to my e-reader" only when it can work and auto-send doesn't already do it. */
	const offerSend = $derived(!!data.status?.can_send_to_ereader && !data.status?.auto_send);
	let sendToEreader = $state(false);
	let into = $state<number[]>();
	/** The picked book is in CWA already, so it can go into libraries without a download. */
	const have = $derived(!!picked?.in_library && picked.in_library > 0 && !!into);

	function ask(r: SourceResult) {
		picked = r;
		sendError = null;
		choosing = false;
		fileId = '';
		dialog?.showModal();
	}

	async function send() {
		if (!picked || sending || !data.source) return;
		sending = true;
		sendError = null;
		const r = picked;
		try {
			const res = await sources.request(data.source, r, r.in_library !== null, offerSend && sendToEreader, (choosing && fileId) || undefined, into);
			requested[r.id] = res.download;
			downloads = [res.download, ...downloads.filter((d) => d.id !== res.download.id)];
			dialog?.close();
		} catch (e) {
			if (e instanceof ApiError) {
				sendError = { code: e.code, message: e.message };
				if (e.code === 'pick_file') choosing = true;
				if (e.code === 'already_in_library') r.in_library = r.in_library ?? -1;
			} else sendError = { code: 'network', message: 'Could not reach the server.' };
		} finally {
			sending = false;
		}
	}

	/** It is in CWA already: just put it into the libraries. */
	async function addHere() {
		if (!picked?.in_library || !into?.length || sending) return;
		sending = true;
		sendError = null;
		const r = picked;
		try {
			await libraries.add([r.in_library!], into);
			if (session.myLibrary && into.includes(session.myLibrary.id)) r.mine = true;
			added[r.id] = true;
			dialog?.close();
		} catch (e) {
			sendError = { code: 'add', message: e instanceof ApiError ? e.message : 'Could not reach the server.' };
		} finally {
			sending = false;
		}
	}
	let added = $state<Record<string, boolean>>({});

	const asked = (d: BookDownload) => (downloads = [d, ...downloads.filter((x) => x.id !== d.id)]);

	const REFUSAL: Record<string, string> = {
		source_unreachable: 'The download source isn’t answering. Try again in a minute.',
		source_auth: 'The download source rejected CWA’s API key. An admin needs to update it in Settings › Integrations.',
		rate_limited: 'That’s a lot of requests in the last hour. Try again later.'
	};

	function size(r: SourceResult) {
		return r.size ?? (r.size_bytes ? `${(r.size_bytes / 1048576).toFixed(1)} MiB` : '');
	}
</script>

<svelte:head><title>{data.q ? `${data.q} · Download sources` : 'Download sources'} · CWA</title></svelte:head>

<PageHeader
	heading={askOnly ? 'Request a *book.*' : data.q ? `Found: *“${data.q}”*` : `Fetch from *${current?.name ?? 'your sources'}.*`}
	subtitle={data.result
		? `${(data.result.found ?? items.length).toLocaleString()} ${data.kind === 'audiobooks' ? 'audiobook' : 'ebook'}${(data.result.found ?? items.length) === 1 ? '' : 's'} on ${current?.name ?? 'the source'} · ${asks ? 'an admin approves requests first' : 'requests land in the library by themselves'}`
		: askOnly ? 'Tell your admin which book you’d like.' : 'Search the apps this server is connected to, pick a book, and it arrives in the library.'}
/>

<RequestTabs />
{#if (enabled || askOnly) && !session.user?.is_child}<NotificationsSection place="requests" />{/if}

{#snippet mine()}
	<aside id="downloads" aria-label="Your downloads" class="min-w-0">
		<div class="mb-2 flex items-baseline justify-between gap-3">
			<h2 class="eyebrow">{enabled ? 'Your downloads' : 'Your requests'}</h2>
			<a class="text-xs text-accent hover:underline" href="{base}/tasks">All tasks</a>
		</div>
		{#if downloads.length}
			<SourceDownloads bind:items={downloads} limit={8} compact />
		{:else}
			<p class="border-y border-line py-4 text-sm text-muted">Books you request show up here, then in the library.</p>
		{/if}
	</aside>
{/snippet}

{#if askOnly}
	<div class="grid grid-cols-1 gap-10 xl:grid-cols-[minmax(0,1fr)_20rem]">
		<AskForm title={data.q} status={data.status} onasked={asked} />
		{@render mine()}
	</div>
{:else if !enabled && !data.result}
	<div class="mx-auto flex max-w-xl flex-col items-center gap-3 py-12 text-center">
		<Icon name="lock" size={28} class="text-subtle" />
		<h2 class="font-serif text-2xl">Not available here</h2>
		<p class="text-sm text-muted">
			{#if session.can('admin')}
				Add a download source in <a class="text-accent hover:underline" href="{base}/admin/integrations">Settings › Integrations</a> to search it from CWA.
			{:else}
				Your account can’t request books from download sources. Ask an administrator.
			{/if}
		</p>
	</div>
{:else}
	{#if all.length > 1}
		<nav class="mb-4 flex flex-wrap gap-1.5" aria-label="Download sources">
			{#each all as x (x.id)}
				<a
					class="chip {x.id === data.source ? 'border-accent bg-accent font-semibold text-accent-fg hover:text-accent-fg!' : ''}"
					aria-current={x.id === data.source ? 'page' : undefined}
					href={href(x.id, data.q, 'ebooks', 'both')}>{x.name}</a
				>
			{/each}
		</nav>
	{/if}
	<form role="search" class="mb-6 flex flex-wrap items-center gap-2" onsubmit={submit}>
		<div class="relative min-w-60 flex-1">
			<Icon name="search" size={16} class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle" />
			<input
				type="search"
				bind:value={query}
				placeholder="Title or author on {current?.name ?? 'the source'}…"
				aria-label="Search {current?.name ?? 'the download source'}"
				class="input pl-9"
			/>
		</div>
		{#if kinds.length > 1}
			<div class="flex rounded-full border border-line p-0.5" role="radiogroup" aria-label="What to look for">
			{#each kinds.map((k) => [k, k === 'audiobooks' ? 'Audiobooks' : 'Ebooks']) as [value, text] (value)}
				<label
					class="cursor-pointer rounded-full px-3 py-1.5 text-sm has-checked:bg-accent has-checked:font-semibold has-checked:text-accent-fg has-focus-visible:ring-2 has-focus-visible:ring-accent"
				>
					<input class="sr-only" type="radio" name="kind" {value} bind:group={kind} />{text}
				</label>
			{/each}
		</div>
		{/if}
		{#if scopes.length > 1}
			<select class="input w-auto" bind:value={scope} aria-label="Match on">
				{#each scopes as sc (sc)}
					<option value={sc}>{sc === 'both' ? 'Title and author' : sc === 'title' ? 'Title only' : 'Author only'}</option>
				{/each}
			</select>
		{/if}
		<button class="btn-primary" type="submit">Search</button>
	</form>

	{#if current?.notice}
		<p class="mb-4 text-sm text-muted">{current.notice}</p>
	{/if}

	{#if data.error}
		<p class="mb-6 flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
			<Icon name="alert" size={16} class="mt-0.5 shrink-0" />
			<span>{REFUSAL[data.error.code] ?? data.error.message}</span>
		</p>
	{/if}

	<div class="grid grid-cols-1 gap-10 xl:grid-cols-[minmax(0,1fr)_20rem]">
		<section aria-label="Results" class="min-w-0">
			{#if data.result && !items.length}
				<p class="py-10 text-center font-serif text-xl text-muted italic">
					Nothing on {current?.name ?? 'the source'} for “{data.q}”. Try fewer words{kinds.length > 1 ? ', or switch between ebooks and audiobooks' : ''}.
				</p>
			{:else if items.length}
				<ul class="flex flex-col divide-y divide-line border-y border-line">
					{#each items as r (r.id)}
						{@const [spine, ink] = colorsFor(r.id, r.title)}
						{@const req = requested[r.id] ?? downloads.find((d) => d.source?.id === data.source && d.item_id === r.id && !['failed', 'declined', 'cancelled'].includes(d.state))}
						<li class="flex gap-4 py-4">
							<span
								class="flex h-24 w-16 shrink-0 items-end rounded-[3px] p-1.5 font-serif text-[0.6rem] leading-tight shadow-[inset_-5px_0_0_rgb(0_0_0/0.2)] ring-1 ring-edge sm:h-28 sm:w-[4.6rem]"
								style="background:{spine};color:{ink}"
								aria-hidden="true"><span class="line-clamp-4">{r.title}</span></span
							>
							<div class="flex min-w-0 flex-1 flex-col gap-1.5">
								<div class="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
									<div class="min-w-0">
										<h3 class="font-serif text-xl leading-tight break-words">{r.title}</h3>
										<p class="text-sm text-muted">
											{r.authors.join(', ') || 'Unknown author'}{#if r.series}<span class="text-subtle">{' · '}{r.series.name}{r.series.index ? ` ${r.series.index}` : ''}</span>{/if}
										</p>
									</div>
									<div class="flex shrink-0 flex-wrap items-center gap-2">
										{#if req?.state === 'in_library' && req.book_id}
											<a class="btn-brass" href="{base}/book/{req.book_id}"><Icon name="library" size={15} />In your library</a>
										{:else if req}
											<a class="btn-outline" href="#downloads"><Icon name="check" size={15} class="text-accent" />Requested</a>
										{:else if r.in_library !== null && r.in_library > 0}
											<a class="btn-brass" href="{base}/book/{r.in_library}"><Icon name="library" size={15} />{r.mine ? 'In your library' : added[r.id] ? 'Added' : 'In CWA'}</a>
											<button class={r.mine ? 'btn-ghost text-xs' : 'btn-outline'} onclick={() => ask(r)}>{!r.mine ? 'Add it' : asks ? 'Request anyway' : 'Download anyway'}</button>
										{:else}
											<button class="btn-brass" onclick={() => ask(r)} disabled={!r.requestable}
												title={!r.requestable ? (r.note ?? 'This source won’t fetch this one') : undefined}
											><Icon name="download" size={15} />{asks ? 'Request' : 'Download'}</button>
										{/if}
									</div>
								</div>
								<div class="flex flex-wrap items-center gap-1.5 text-xs">
									{#each r.badges as b (b.label)}
										<span
											class="rounded-full px-2 py-0.5 {b.tone === 'accent'
												? 'bg-accent font-semibold text-accent-fg'
												: b.tone === 'warning'
													? 'border border-accent/60 text-accent'
													: 'border border-line text-muted'}">{b.label}</span
										>
									{/each}
									{#each r.formats as f (f)}<span class="rounded-full bg-surface-2 px-2 py-0.5 uppercase">{f}</span>{/each}
									{#if size(r)}<span class="text-subtle tabular-nums">{size(r)}</span>{/if}
									{#if r.language}<span class="text-subtle">{r.language}</span>{/if}
									{#each r.stats as st (st.label)}<span class="text-subtle tabular-nums">{st.label} {st.value}</span>{/each}
								</div>
								{#if !r.requestable && r.note}<p class="text-xs text-subtle">{r.note}</p>{/if}
								{#if r.description}<p class="line-clamp-2 text-sm text-muted">{r.description}</p>{/if}
							</div>
						</li>
					{/each}
				</ul>
				{#if moreError}<p class="mt-3 text-sm text-danger" role="alert">{moreError}</p>{/if}
				{#if hasMore}
					<div class="mt-6 flex justify-center">
						<button class="btn-outline" onclick={more} disabled={loadingMore}>{loadingMore ? 'Loading…' : 'Show more'}</button>
					</div>
				{/if}
			{:else if !data.error}
				<p class="py-10 text-center font-serif text-xl text-muted italic">
					Name a title or an author. Books you already own are marked, so you don’t fetch them twice.
				</p>
			{/if}
			{#if data.q && session.user?.features?.book_requests}
				{#key data.q}
					<details class="mt-8 border-t border-line pt-5" open={!!data.result && !items.length}>
						<summary class="cursor-pointer text-sm text-accent hover:underline">Can’t find it? Ask for it anyway</summary>
						<div class="mt-4"><AskForm title={data.scope === 'author' ? '' : data.q} status={data.status} onasked={asked} /></div>
					</details>
				{/key}
			{/if}
		</section>

		{@render mine()}
	</div>
{/if}

<dialog
	bind:this={dialog}
	class="m-auto w-[min(30rem,calc(100vw-2rem))] rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
>
	{#if picked}
		<div class="p-5">
			<p class="eyebrow">Request from {current?.name ?? 'the download source'}</p>
			<h2 class="mt-1 font-serif text-2xl leading-tight">{picked.title}</h2>
			<p class="text-sm text-muted">{picked.authors.join(', ')}</p>
			<dl class="mt-4 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
				<dt class="text-subtle">Formats</dt>
				<dd class="uppercase">{picked.formats.join(', ') || '—'}</dd>
				<dt class="text-subtle">Size</dt>
				<dd>{size(picked) || '—'}{picked.files && picked.files > 1 ? ` · ${picked.files} files` : ''}</dd>
				{#each picked.stats as st (st.label)}
					<dt class="text-subtle">{st.label}</dt>
					<dd>{st.value}</dd>
				{/each}
			</dl>
			{#if picked.badges.length}
				<p class="mt-4 flex flex-wrap gap-1.5 text-xs">
					{#each picked.badges as b (b.label)}<span class="rounded-full border border-line px-2 py-0.5">{b.label}</span>{/each}
				</p>
			{/if}
			{#if picked.in_library}
				<p class="mt-3 text-sm text-muted">{have ? 'CWA already seems to have this book. Add it to the libraries you choose; nothing is downloaded.' : 'CWA already seems to have this book. It will be added again.'}</p>
			{/if}
			<div class="mt-4"><LibraryPicker bind:value={into} disabled={sending} /></div>
			{#if offerSend}
				<label class="mt-4 flex items-center gap-2 text-sm">
					<input type="checkbox" class="size-4 accent-[var(--ns-brass)]" bind:checked={sendToEreader} />
					Send it to my e-reader when it arrives
				</label>
			{:else if data.status?.auto_send}
				<p class="mt-4 text-sm text-muted">Auto-send will email it to your e-reader when it arrives.</p>
			{/if}
			<p class="mt-3 text-xs text-subtle">
				{#if asks}An admin has to approve it before it downloads.{/if}
				The file lands in CWA’s ingest folder and is imported like any other book.{data.status?.requested_shelf
					? ' It also goes on your Requested shelf.'
					: ''}
			</p>
			{#if sendError?.code === 'pick_file'}
				<p class="mt-3 text-sm" role="alert">{sendError.message}. Choose one yourself:</p>
			{:else if sendError}
				<p class="mt-3 text-sm text-danger" role="alert">
					{REFUSAL[sendError.code] ?? sendError.message}
				</p>
			{/if}
			{#if choosing && data.source}
				<div class="mt-3">
					<FilePicker source={data.source} bind:chosen={fileId}
						book={{ item_id: picked.id, title: picked.title, authors: picked.authors, kind: picked.kind ?? 'ebooks' }} />
				</div>
			{:else if current?.picks_files && !asks}
				<button class="mt-3 text-sm text-accent hover:underline" onclick={() => (choosing = true)}>Choose the file myself</button>
			{/if}
			<div class="mt-5 flex flex-wrap justify-end gap-2">
				<button class="btn-ghost" onclick={() => dialog?.close()}>Cancel</button>
				{#if have}
					<button class="btn-primary" onclick={addHere} disabled={sending || !into?.length}><Icon name="plus" size={15} />{sending ? 'Adding…' : 'Add it'}</button>
				{/if}
				<button class={have ? 'btn-outline' : 'btn-primary'} onclick={send} disabled={sending || (choosing && !fileId)}>
					<Icon name="download" size={15} />{sending ? 'Sending…' : asks ? 'Send request' : picked.in_library ? 'Download again' : 'Download'}
				</button>
			</div>
		</div>
	{/if}
</dialog>
