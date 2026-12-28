<script lang="ts">
	import { dateLocale } from '$lib/i18n';
	import { invalidate } from '$app/navigation';
	import { ApiError, upcoming, type UpcomingEntry, type UpcomingFound } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import LibraryPicker from '$lib/components/LibraryPicker.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import NotificationsSection from '$lib/components/settings/NotificationsSection.svelte';
	import RequestTabs from '$lib/components/downloads/RequestTabs.svelte';
	import SeriesNewsList from '$lib/components/series/SeriesNewsList.svelte';
	import { session } from '$lib/state/session.svelte';
	import { colorsFor } from '$lib/spines';
	import { nextStep, releaseLabel } from '$lib/upcoming';

	let { data } = $props();

	const say = (e: unknown) => (e instanceof ApiError ? e.message : 'Could not reach the server.');

	// ---- find the book ------------------------------------------------------------------
	// svelte-ignore state_referenced_locally
	let query = $state(data.q);
	let looking = $state(false);
	let found = $state<UpcomingFound[] | null>(null);
	let answered = $state(true);
	let lookupError = $state('');

	async function lookup(event: SubmitEvent) {
		event.preventDefault();
		if (looking || !query.trim()) return;
		looking = true;
		lookupError = done = '';
		picked = null;
		formOpen = false;
		try {
			const r = await upcoming.lookup(query.trim());
			found = r.items;
			answered = r.answered;
		} catch (e) {
			lookupError = say(e);
		} finally {
			looking = false;
		}
	}

	// ---- the form -----------------------------------------------------------------------
	const LANGUAGES = ['eng', 'deu', 'fra', 'spa', 'ita', 'nld', 'por', 'pol', 'rus', 'swe', 'dan', 'nor', 'fin', 'ces', 'hun', 'tur', 'jpn', 'zho', 'kor'];
	const languageName = new Intl.DisplayNames([dateLocale ?? 'en'], { type: 'language' });
	const browserLanguage = LANGUAGES.find((c) => languageName.of(c) === languageName.of(navigator.language.split('-')[0])) ?? '';

	let formOpen = $state(false);
	let picked = $state<UpcomingFound | null>(null);
	let title = $state('');
	let author = $state('');
	let day = $state('');
	let language = $state(browserLanguage);
	let sendToEreader = $state(false);
	let into = $state<number[]>();
	let busy = $state(false);
	let error = $state('');
	let done = $state('');
	/** The book the server says the library has; adding again insists. */
	let owned = $state('');
	let formEl = $state<HTMLFormElement>();

	const key = $derived(`${title.trim()}|${author.trim()}`);
	const offerSend = $derived(data.list.can_send_to_ereader && !data.list.auto_send);
	/** The date still is the provider's, so CWA keeps checking it. */
	const fromProvider = $derived(!!picked?.release_date && day === picked.release_date);
	const languages = $derived(language && !LANGUAGES.includes(language) ? [language, ...LANGUAGES] : LANGUAGES);

	function open(b: UpcomingFound | null) {
		picked = b;
		title = b?.title ?? query.trim();
		author = b?.authors.join(', ') ?? '';
		day = b?.release_date ?? '';
		language = b?.language ?? browserLanguage;
		error = owned = done = '';
		formOpen = true;
		requestAnimationFrame(() => formEl?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }));
	}

	async function add(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		error = '';
		const same = picked && title.trim() === picked.title;
		try {
			const r = await upcoming.add({
				title: title.trim(),
				authors: same && author.trim() === picked!.authors.join(', ') ? picked!.authors : author.split(',').map((a) => a.trim()).filter(Boolean),
				language: language || undefined,
				release_date: day || undefined,
				date_source: fromProvider ? picked!.provider : undefined,
				date_rough: fromProvider ? picked!.date_rough : undefined,
				...(same ? { cover: picked!.cover, series: picked!.series, series_index: picked!.series_index, isbns: picked!.isbns, provider: picked!.provider, provider_id: picked!.provider_id } : {}),
				send_to_ereader: offerSend && sendToEreader,
				force: owned === key,
				libraries: into
			});
			done = r.duplicate
				? `“${r.entry.book.title}” is on your list already.`
				: r.entry.state === 'waiting_approval'
					? `Added “${r.entry.book.title}”. CWA looks for it once an admin approves it.`
					: `Added “${r.entry.book.title}”.`;
			formOpen = false;
			found = picked = null;
			query = owned = '';
			await invalidate('app:upcoming');
		} catch (e) {
			if (e instanceof ApiError && e.code === 'already_in_library') owned = key;
			else error = say(e);
		} finally {
			busy = false;
		}
	}

	// ---- the list -----------------------------------------------------------------------
	let editing = $state<number | null>(null);
	let newDay = $state('');
	let listError = $state('');

	async function change(call: () => Promise<unknown>) {
		listError = '';
		try {
			await call();
			editing = null;
		} catch (e) {
			listError = say(e);
		}
		await invalidate('app:upcoming');
	}

	const STATE: Partial<Record<UpcomingEntry['state'], string>> = {
		waiting_approval: 'Waiting for an admin’s OK',
		queued: 'Downloading',
		downloading: 'Downloading',
		transferring: 'Downloading',
		importing: 'Importing',
		declined: 'An admin declined it'
	};
	const settled = (e: UpcomingEntry) => e.state !== 'waiting_approval' && e.state !== 'looking';
</script>

<svelte:head><title>Upcoming · CWA</title></svelte:head>

<PageHeader heading="Up*coming.*" subtitle="Add a book that isn’t out yet. CWA looks for it from its release day until it arrives." />

<RequestTabs />
{#if !session.user?.is_child}<NotificationsSection place="requests" />{/if}

<section class="mb-12 max-w-3xl" aria-label="Add a book">
	<form role="search" class="flex flex-wrap items-center gap-2" onsubmit={lookup}>
		<div class="relative min-w-60 flex-1">
			<Icon name="search" size={16} class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle" />
			<input type="search" bind:value={query} class="input pl-9" maxlength="200" placeholder="Title and author…" aria-label="Find an upcoming book" />
		</div>
		<button class="btn-primary" type="submit" disabled={looking || !query.trim()}>{looking ? 'Looking…' : 'Find it'}</button>
	</form>
	{#if done}<div class="mt-4"><Notice kind="success">{done}</Notice></div>{/if}
	{#if lookupError}<div class="mt-4"><Notice kind="error">{lookupError}</Notice></div>{/if}

	{#if found && !formOpen}
		{#if found.length}
			<ul class="mt-4 divide-y divide-line border-y border-line" aria-label="Books found">
				{#each found as b, i (`${i}:${b.provider}:${b.provider_id}`)}
					{@const [spine] = colorsFor(b.provider_id, b.title)}
					<li class="flex items-center gap-4 py-3">
						{#if b.cover}
							<img src={b.cover} alt="" loading="lazy" referrerpolicy="no-referrer" class="h-20 w-14 shrink-0 rounded-[3px] object-cover ring-1 ring-edge" />
						{:else}
							<span class="h-20 w-14 shrink-0 rounded-[3px] ring-1 ring-edge" style="background:{spine}" aria-hidden="true"></span>
						{/if}
						<div class="min-w-0 flex-1">
							<h3 class="font-serif text-lg leading-tight break-words">{b.title}</h3>
							<p class="text-sm text-muted">{b.authors.join(', ')}{#if b.series}<span class="text-subtle">{' · '}{b.series}{b.series_index ? ` ${b.series_index}` : ''}</span>{/if}</p>
							<p class="mt-1 text-xs tabular-nums {b.out ? 'text-subtle' : 'text-accent'}">{releaseLabel(b)}{#if b.in_library}<span class="text-subtle">{' · '}In your library</span>{/if}</p>
						</div>
						<button class="btn-outline shrink-0" onclick={() => open(b)} aria-label="Choose {b.title}">Choose</button>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="mt-4 text-sm text-muted">{answered ? 'No metadata provider knows this book.' : 'No metadata provider answered.'} You can still add it by hand.</p>
		{/if}
		<button class="btn-ghost mt-3" onclick={() => open(null)}>{found.length ? 'None of these? Add it by hand' : 'Add it by hand'}</button>
	{/if}

	{#if formOpen}
		<form bind:this={formEl} onsubmit={add} class="mt-5 max-w-xl" aria-label="Wait for this book">
			{#if error}<Notice kind="error">{error}</Notice>{/if}
			{#if owned && owned === key}<Notice kind="error">The library already seems to have this book. Press the button again to add it anyway.</Notice>{/if}
			<div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
				<label class="text-sm">Title <input class="input mt-1" bind:value={title} required maxlength="500" /></label>
				<label class="text-sm">Author <input class="input mt-1" bind:value={author} required maxlength="500" /></label>
				<label class="text-sm">Release date <input class="input mt-1" type="date" bind:value={day} min="1000-01-01" max="2100-12-31" /></label>
				<label class="text-sm">Language
					<select class="input mt-1" bind:value={language}>
						<option value="">Any language</option>
						{#each languages as code (code)}<option value={code}>{languageName.of(code)}</option>{/each}
					</select>
				</label>
			</div>
			<p class="mt-2 text-xs text-subtle">
				{#if fromProvider}
					{picked!.date_rough ? `${picked!.provider_name} only gives the year.` : `Date from ${picked!.provider_name}.`} CWA checks it again until release day. Change it to use your own.
				{:else if day}
					Your own date. CWA won’t change it.
				{:else}
					No release date found. Type one if you know it; otherwise CWA searches once a week and keeps checking for a date.
				{/if}
			</p>
			<div class="mt-4"><LibraryPicker bind:value={into} disabled={busy} /></div>
			{#if offerSend}
				<label class="mt-4 flex items-center gap-2 text-sm">
					<input type="checkbox" class="size-4 accent-[var(--ns-brass)]" bind:checked={sendToEreader} />
					Send it to my e-reader when it arrives
				</label>
			{/if}
			{#if data.list.needs_approval}<p class="mt-3 text-xs text-subtle">An admin has to approve it once.</p>{/if}
			<div class="mt-4 flex gap-2">
				<button class="btn-primary" type="submit" disabled={busy || !title.trim() || !author.trim()}>{busy ? 'Adding…' : 'Wait for this book'}</button>
				<button class="btn-ghost" type="button" onclick={() => (formOpen = false)}>Back</button>
			</div>
		</form>
	{/if}
</section>

{#if data.news}<SeriesNewsList news={data.news} />{/if}

<section aria-labelledby="waiting-for">
	<h2 id="waiting-for" class="eyebrow mb-2">Your list</h2>
	{#if listError}<Notice kind="error">{listError}</Notice>{/if}
	{#if data.list.items.length}
		<ul class="max-w-3xl divide-y divide-line border-y border-line" aria-label="Your list">
			{#each data.list.items as e (e.id)}
				{@const b = e.book}
				{@const [spine] = colorsFor(String(b.id), b.title)}
				<li class="flex flex-wrap items-center gap-x-4 gap-y-3 py-4">
					{#if b.cover}
						<img src={b.cover} alt="" loading="lazy" referrerpolicy="no-referrer" class="h-20 w-14 shrink-0 rounded-[3px] object-cover ring-1 ring-edge" />
					{:else}
						<span class="h-20 w-14 shrink-0 rounded-[3px] ring-1 ring-edge" style="background:{spine}" aria-hidden="true"></span>
					{/if}
					<div class="min-w-0 flex-1 basis-48">
						<h3 class="font-serif text-xl leading-tight break-words">{b.title}</h3>
						<p class="text-sm text-muted">{b.authors.join(', ')}</p>
						<p class="mt-1 flex flex-wrap gap-x-3 text-sm tabular-nums">
							<span class={b.out ? 'text-muted' : 'text-accent'}>{releaseLabel(b)}</span>
							<span class="text-subtle">{STATE[e.state] ?? nextStep(b)}</span>
						</p>
						{#if e.reason}<p class="mt-1 text-sm break-words text-muted">“{e.reason}”</p>{/if}
						{#if editing === e.id}
							<form class="mt-3 flex flex-wrap items-center gap-2" onsubmit={(ev) => { ev.preventDefault(); if (newDay) change(() => upcoming.setDate(e.id, newDay)); }}>
								<input class="input w-auto" type="date" bind:value={newDay} required min="1000-01-01" max="2100-12-31" aria-label="Release date of {b.title}" />
								<button class="btn-primary" type="submit">Save</button>
								{#if b.date_source === 'typed'}<button class="btn-ghost" type="button" onclick={() => change(() => upcoming.setDate(e.id, null))}>Look it up</button>{/if}
								<button class="btn-ghost" type="button" onclick={() => (editing = null)}>Back</button>
							</form>
						{/if}
					</div>
					{#if e.state === 'declined'}
						<button class="btn-ghost" onclick={() => change(() => upcoming.cancel(e.id))} aria-label="Remove {b.title}">Remove</button>
					{:else if !settled(e) && editing !== e.id}
						<div class="flex gap-2">
							<button class="btn-ghost" onclick={() => { editing = e.id; newDay = b.date_rough ? '' : (b.release_date ?? ''); }} aria-label="{b.release_date ? 'Change' : 'Set'} the date of {b.title}">{b.release_date ? 'Change date' : 'Set date'}</button>
							<button class="btn-ghost" onclick={() => change(() => upcoming.cancel(e.id))} aria-label="Cancel {b.title}">Cancel</button>
						</div>
					{/if}
				</li>
			{/each}
		</ul>
		{#if data.list.requested_shelf}<p class="mt-3 text-xs text-subtle">Books that arrive go on your Requested shelf.</p>{/if}
	{:else}
		<p class="max-w-3xl border-y border-line py-6 text-sm text-muted">Nothing yet. Find a book above to wait for it.</p>
	{/if}
</section>
