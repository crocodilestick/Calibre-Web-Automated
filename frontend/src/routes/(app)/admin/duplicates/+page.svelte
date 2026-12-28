<script lang="ts">
	import { base } from '$app/paths';
	import { invalidate } from '$app/navigation';
	import { page } from '$app/state';
	import { onDestroy } from 'svelte';
	import {
		duplicates,
		type DuplicateGroup,
		type DuplicateList,
		type DuplicateResolveResult,
		type DuplicateStrategy
	} from '$lib/api/admin';
	import Cover from '$lib/components/Cover.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';
	import { RESOLVE_STRATEGIES } from '$lib/cwa-settings';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';

	// Also the Duplicates view of the Review tab (admin/review/duplicates), which brings its own tabs.
	let { data } = $props();
	const list = $derived(data.list);

	function refresh() {
		reviewQueue.refresh();
		return invalidate('admin:duplicates');
	}

	// Full scan; poll while one runs so the list fills in when it is done.
	const scanTask = new Task();
	async function scan() {
		const r = await scanTask.run(() => duplicates.scan());
		if (r) {
			scanTask.done = r.already_running ? 'A scan is already running.' : 'Scan queued.';
			refresh();
		}
	}
	const timer = setInterval(() => list.scan_running && refresh(), 4000);
	onDestroy(() => clearInterval(timer));

	const dismissTask = new Task();
	async function dismiss(g: DuplicateGroup) {
		if (await dismissTask.run(() => duplicates.dismiss(g.group_hash))) {
			toggle(g.group_hash, false);
			refresh();
		}
	}
	async function undismiss(hash: string) {
		if (await dismissTask.run(() => duplicates.undismiss(hash))) refresh();
	}

	const restoreTask = new Task();
	let restoring = $state<number | null>(null);
	async function restore(id: number) {
		restoring = id;
		if (await restoreTask.run(() => duplicates.restore(id), 'Restored, and marked “Not a duplicate” so it stays.')) {
			refresh();
			if (older) await showRemoved(older.length);
		}
		restoring = null;
	}

	// The list brings the newest removals; "Show more" asks for older ones as well.
	const moreTask = new Task();
	let older = $state<DuplicateList['removed'] | null>(null);
	const removed = $derived(older ?? list.removed);
	async function showRemoved(limit: number) {
		const r = await moreTask.run(() => duplicates.removed(limit));
		if (r) older = r.items;
	}

	const DOUBTS: Record<NonNullable<DuplicateGroup['doubt']>, string> = {
		loose_criteria: 'Never resolved automatically: title and author aren’t both compared.',
		unknown_author: 'Never resolved automatically: the author is unknown.',
		unknown_language: 'Never resolved automatically: a copy has no language.',
		other_series: 'Never resolved automatically: the copies are in different series.',
		comic_and_text: 'Never resolved automatically: one is a comic and another isn’t.',
		other_edition: 'Never resolved automatically: the copies have different ISBNs, so they may be different editions.'
	};
	/** Formats only the deleted copies have. */
	const lost = (p: DuplicateResolveResult['preview'][number]) =>
		[...new Set(p.deleted_books_info.flatMap((b) => b.formats))].filter((f) => !p.kept_book_formats.includes(f));

	// Preview (dry run) first, then the real thing behind a confirm.
	let chosen = $state<DuplicateStrategy | null>(null);
	const strategy = $derived(chosen ?? list.strategy);
	let selected = $state(new Set<string>());
	const resolveTask = new Task();
	let result = $state<DuplicateResolveResult | null>(null);
	let confirming = $state(false);
	const scope = $derived(selected.size ? [...selected] : undefined);

	function toggle(hash: string, on: boolean) {
		const next = new Set(selected);
		if (on) next.add(hash);
		else next.delete(hash);
		selected = next;
	}

	async function resolve(dry_run: boolean) {
		const r = await resolveTask.run(() => duplicates.resolve({ strategy, dry_run, group_hashes: scope }));
		if (r) {
			result = r;
			if (!dry_run) {
				selected = new Set();
				refresh();
			}
		}
	}

	const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : '—');
</script>

<svelte:head><title>Duplicates · Admin</title></svelte:head>

{#if page.url.pathname.startsWith(`${base}/admin/duplicates`)}
	<SubTabs tabs={[{ href: '/admin/duplicates/settings', label: 'Settings' }, { href: '/admin/duplicates', label: 'Review' }]} />
{/if}

<Section title="Duplicate books" description="Books that look like copies of each other">
	{#snippet actions()}
		<button class="btn-outline" disabled={scanTask.busy || list.scan_running} onclick={scan}>
			{list.scan_running ? 'Scanning…' : scanTask.busy ? 'Queueing…' : 'Scan library'}
		</button>
	{/snippet}
	{#if scanTask.error}<Notice kind="error">{scanTask.error}</Notice>{/if}
	{#if scanTask.done}<Notice kind="success">{scanTask.done}</Notice>{/if}
	{#if list.scan_running}
		<Notice>A full scan is running; this list refreshes when it finishes.</Notice>
	{:else if list.needs_full_scan}
		<Notice>The list is out of date. Press “Scan library” to compare all books again.</Notice>
	{/if}
	<p class="text-sm text-muted">
		<span>{list.total} group{list.total === 1 ? '' : 's'}</span>
		{#if list.next_scan_run}<span aria-hidden="true">·</span> <span>Next scheduled scan: {when(list.next_scan_run)}</span>{/if}
		<span aria-hidden="true">·</span> <a class="text-accent" href="{base}/admin/duplicates/settings">{list.auto_resolve ? 'Resolved automatically' : 'Not resolved automatically'}</a>
	</p>
	{#if list.dismissed.length}
		<div class="mt-3 flex flex-wrap items-center gap-2 text-sm">
			<span class="text-subtle">Not duplicates:</span>
			{#each list.dismissed as d (d.group_hash)}
				<span class="chip" title={d.author}>{d.title}
					<button class="ml-1 underline" aria-label="Undo for {d.title}" disabled={dismissTask.busy} onclick={() => undismiss(d.group_hash)}>Undo</button>
				</span>
			{/each}
		</div>
	{/if}
	{#if dismissTask.error}<div class="mt-3"><Notice kind="error">{dismissTask.error}</Notice></div>{/if}
</Section>

{#if list.items.length || result}
<Section title="Resolve now" description="Once, for the groups below: keep one book each, and back up and delete the rest">
	<div class="flex flex-wrap items-end gap-3">
		<label class="w-full min-w-0 text-sm sm:w-auto sm:flex-1">Which copy to keep
			<select class="input mt-1" value={strategy} onchange={(e) => (chosen = e.currentTarget.value as DuplicateStrategy)}>
				{#each RESOLVE_STRATEGIES as s (s.value)}<option value={s.value}>{s.label}</option>{/each}
			</select>
		</label>
		<button class="btn-outline" disabled={resolveTask.busy || !list.total} onclick={() => resolve(true)}>Preview</button>
		<button class="btn-primary" disabled={resolveTask.busy || !list.total} onclick={() => (confirming = true)}>Resolve…</button>
	</div>
	<p class="mt-2 text-xs text-subtle">
		{selected.size ? `Only the ${selected.size} selected group${selected.size === 1 ? '' : 's'}.` : 'All groups below, except those that are never resolved automatically. Tick groups to choose them yourself.'}
	</p>
	{#if resolveTask.busy}<p class="mt-3 text-sm text-muted">Working…</p>{/if}
	{#if resolveTask.error}<div class="mt-3"><Notice kind="error">{resolveTask.error}</Notice></div>{/if}
	{#if result}
		<div class="mt-4 border-t border-line pt-3">
			<p class="text-sm">
				{result.dry_run ? 'Preview:' : 'Done:'}
				{result.resolved_count} group{result.resolved_count === 1 ? '' : 's'},
				{result.kept_count} kept, {result.deleted_count} {result.dry_run ? 'would be' : ''} deleted.
			</p>
			{#each result.errors as err, i (i)}<p class="mt-1 text-sm text-danger">{err}</p>{/each}
			{#if result.preview.length}
				<ul class="mt-2 divide-y divide-line text-sm">
					{#each result.preview as p (p.group_hash)}
						<li class="py-2">
							<span class="font-serif text-base">{p.title}</span> <span class="text-muted">· {p.author}</span>
							<div class="text-xs text-muted">
								Keep <a class="text-accent" href="{base}/book/{p.kept_book_id}">#{p.kept_book_id}</a>
								({p.kept_book_timestamp}{p.kept_book_formats.length ? `, ${p.kept_book_formats.join(', ')}` : ''}); delete
								{#each p.deleted_books_info as b, i (b.id)}{i ? ', ' : ''}<a class="text-accent" href="{base}/book/{b.id}">#{b.id}</a>{/each}
								{#if lost(p).length}<span aria-hidden="true">·</span> <span class="text-danger">Only in the deleted {p.deleted_books_info.length === 1 ? 'copy' : 'copies'}: {lost(p).join(', ')}</span>{/if}
							</div>
						</li>
					{/each}
				</ul>
			{/if}
		</div>
	{/if}
</Section>
{/if}

{#if list.items.length}
	<ul class="space-y-4">
		{#each list.items as g (g.group_hash)}
			<li class="rounded-card border border-line bg-surface p-4 shadow-card">
				<div class="flex flex-wrap items-start gap-3">
					<label class="mt-1 flex items-center">
						<input type="checkbox" class="size-4 accent-[var(--color-accent)]" aria-label="Select {g.title}"
							checked={selected.has(g.group_hash)} onchange={(e) => toggle(g.group_hash, e.currentTarget.checked)} />
					</label>
					<div class="min-w-0 flex-1">
						<h3 class="font-serif text-lg leading-tight">{g.title}</h3>
						<p class="text-sm text-muted">{g.author} · {g.count} copies</p>
						{#if g.doubt}<p class="text-xs text-subtle">{DOUBTS[g.doubt]}</p>{/if}
					</div>
					<button class="btn-ghost px-3 py-1 text-sm" disabled={dismissTask.busy} onclick={() => dismiss(g)}>Not a duplicate</button>
				</div>
				<div class="mt-3 flex gap-3 overflow-x-auto pb-1">
					{#each g.books as b (b.id)}
						<a href="{base}/book/{b.id}" class="w-24 shrink-0 text-xs">
							<Cover src={b.cover_url} alt={b.title} title={b.title} author={b.authors[0] ?? ''} seed={b.id} />
							<span class="mt-1 block text-muted">#{b.id} · {b.formats.map((f) => (b.format_origins?.[f.toUpperCase()] ? `${f} (from ${b.format_origins[f.toUpperCase()]})` : f)).join(', ') || 'no files'}</span>
							{#if b.date_added}<span class="block text-subtle">{new Date(b.date_added).toLocaleDateString()}</span>{/if}
						</a>
					{/each}
				</div>
			</li>
		{/each}
	</ul>
	<Pager page={list.page} pages={list.pages} />
{:else}
	<p class="py-10 text-center font-serif text-lg text-muted">
		{list.needs_full_scan ? 'CWA hasn’t compared the books yet. Press “Scan library”.' : 'No duplicates. Every book stands alone.'}
	</p>
{/if}

{#if list.removed.length}
	<div class="mt-6">
		<Section title="Recently removed" description="Copies deleted as duplicates. Restore brings one back as a book of its own">
			{#if restoreTask.error}<Notice kind="error">{restoreTask.error}</Notice>{/if}
			{#if restoreTask.done}<Notice kind="success">{restoreTask.done}</Notice>{/if}
			<ul class="divide-y divide-line text-sm">
				{#each removed as r (r.id)}
					<li class="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-2">
						<div class="min-w-0 flex-1">
						<span class="font-medium">{r.title}</span> <span class="text-muted">· {r.author}</span>
						<span class="block text-xs text-subtle">
							<span>{when(r.date)}</span> <span aria-hidden="true">·</span>
							{#if r.automatic}<span>{r.deleted} {r.deleted === 1 ? 'copy' : 'copies'} removed automatically</span>
							{:else}<span>{r.deleted} {r.deleted === 1 ? 'copy' : 'copies'} removed by hand</span>{/if}
							<span aria-hidden="true">·</span> <span>Kept: <a class="text-accent" href="{base}/book/{r.kept_id}">#{r.kept_id}</a></span>
						</span>
						{#if r.restored.length}
							<span class="block text-xs text-subtle">Restored as: {#each r.restored as id, i (id)}{i ? ', ' : ''}<a class="text-accent" href="{base}/book/{id}">#{id}</a>{/each}</span>
						{/if}
						{#if r.backup}<span class="block break-all text-xs text-subtle">Backup: {r.backup}</span>
						{:else if !r.restored.length}<span class="block text-xs text-subtle">No backup left.</span>{/if}
						</div>
						{#if r.backup && session.can('admin')}
							<button class="btn-ghost px-3 py-1 text-sm" aria-label="Restore {r.title}" disabled={restoreTask.busy} onclick={() => restore(r.id)}>{restoring === r.id ? 'Restoring…' : 'Restore'}</button>
						{/if}
					</li>
				{/each}
			</ul>
			{#if moreTask.error}<Notice kind="error">{moreTask.error}</Notice>{/if}
			{#if removed.length < Math.min(list.removed_total, 1000)}
				<button class="btn-outline mt-3" disabled={moreTask.busy} onclick={() => showRemoved(removed.length + 50)}>{moreTask.busy ? 'Loading…' : 'Show more'}</button>
			{/if}
		</Section>
	</div>
{/if}

<ConfirmDialog bind:open={confirming} title="Resolve duplicates?" confirmLabel="Resolve" danger onconfirm={() => resolve(false)}>
	{selected.size ? `The ${selected.size} selected group${selected.size === 1 ? '' : 's'}` : 'Every group below, except those that are never resolved automatically,'} will be resolved
	once with “{RESOLVE_STRATEGIES.find((s) => s.value === strategy)?.label}”. The other copies are backed up and deleted from the library.
	Run a preview first if unsure.
</ConfirmDialog>
