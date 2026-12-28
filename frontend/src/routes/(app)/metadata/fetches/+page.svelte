<script lang="ts">
	// How a "Fetch metadata" run over chosen books went (cps/api/metadata_refresh.py): progress
	// while it works, what changed on each book, and undo for one book or all of them.
	import { goto, invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { metadataRefresh, REFRESH_FIELDS, UNDO_BOOKS, type RefreshedBook, type RefreshGroup } from '$api';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import type { FetchedField } from '$lib/api/metadata';
	import { changeText, FIELD_LABEL, nameList } from '$lib/fetched-metadata';
	import { inSentence, plural } from '$lib/i18n';
	import { withParams } from '$lib/paging';
	import { savedAgo } from '$lib/reader/position';
	import { Task } from '$lib/task.svelte';

	const POLL_MS = 4000;

	let { data } = $props();
	const detail = $derived(data.detail);
	const run = $derived(detail?.run ?? null);
	const runId = $derived(run?.id);
	const looked = $derived(run ? run.total - run.waiting : 0);
	const share = $derived(run?.total ? Math.round((looked / run.total) * 100) : 0);

	const LABELS: Record<RefreshGroup | 'all', string> = {
		all: 'All',
		changed: 'Changed',
		unmatched: 'No match',
		same: 'Nothing new',
		unanswered: 'No answer',
		waiting: 'Not looked up'
	};
	const filters = $derived(
		(Object.keys(LABELS) as (RefreshGroup | 'all')[]).filter((k) => k === 'all' || k === data.show || detail?.counts[k])
	);

	let open = $state<number | null>(null);
	let asking = $state(false);
	let undone = $state<{ at: number; of: number } | null>(null);
	let done = $state('');
	let failures = $state<string[]>([]);
	const act = new Task();

	const refresh = () => invalidate('app:metadata-fetches');

	$effect(() => {
		void detail;
		if (!run?.running) return;
		const timer = setTimeout(refresh, POLL_MS);
		return () => clearTimeout(timer);
	});

	// Another run starts clean.
	$effect(() => {
		void runId;
		return () => {
			done = '';
			failures = [];
			open = null;
		};
	});

	async function stop() {
		if (run && (await act.run(() => metadataRefresh.stop(run.id)))) await refresh();
	}

	async function undo(ids: number[]) {
		if (!run) return;
		const id = run.id;
		let books = 0;
		let kept = 0;
		done = '';
		failures = [];
		for (let at = 0; at < ids.length; at += UNDO_BOOKS) {
			undone = { at, of: ids.length };
			const r = await act.run(() => metadataRefresh.undo(id, ids.slice(at, at + UNDO_BOOKS)));
			if (!r) break;
			books += r.done.length;
			kept += r.kept;
			failures = [...failures, ...r.failed.map((f) => f.message)];
		}
		await refresh();
		undone = null;
		if (books) done = `${plural(books, 'book')} put back.`;
		if (kept) done += ` ${plural(kept, 'book')} kept a detail that was edited since, or whose old cover is gone.`;
	}

	async function again() {
		if (!detail || !run) return;
		const { mode, fields } = run;
		const started = await act.run(() => metadataRefresh.start(detail.again, mode, fields));
		if (started) await goto(`${base}/metadata/fetches?run=${started.run.id}`);
	}

	const inText = (f: FetchedField) => (f === 'published_date' ? 'publication date' : inSentence(FIELD_LABEL[f]));

	function outcome(item: RefreshedBook): string {
		if (item.undone) return 'Undone';
		switch (item.outcome) {
			case 'applied':
				return item.changes.length ? `New: ${nameList(item.changes.map((c) => inText(c.field)))}` : 'Changed';
			case 'nothing_new':
				return 'Nothing new to add';
			case 'skipped':
				return 'Skipped: its description says to leave it alone';
			case 'unsure':
				return 'Only a possible match, so nothing was changed';
			case 'no_match':
				return 'No provider knows this book';
			case 'no_answer':
				return 'A provider did not answer, or its cover could not be loaded';
			default:
				return run?.running ? 'Waiting' : 'Not looked up';
		}
	}
</script>

<svelte:head><title>Metadata fetches · CWA</title></svelte:head>

<PageHeader heading="Metadata *fetches*" subtitle="What changed on the books you fetched metadata for." />

{#if !detail || !run}
	<div class="rounded-xl border border-dashed border-line px-6 py-16 text-center">
		<p class="font-serif text-xl text-muted italic">Nothing fetched yet.</p>
		<p class="mt-2 text-sm text-subtle">Select books in the library, then Edit, then Fetch metadata.</p>
		<a class="btn-outline mt-5" href="{base}/">Go to the library</a>
	</div>
{:else}
	<section class="rounded-card border border-line bg-surface p-5" aria-label="This fetch">
		<div class="flex flex-wrap items-start justify-between gap-4">
			<div class="min-w-0">
				<h2 class="font-serif text-2xl">{plural(run.total, 'book')}</h2>
				<p class="mt-1 text-sm text-muted">{run.started_by} · {savedAgo(run.started_at)}</p>
				<p class="mt-1 text-sm text-muted">{run.mode === 'fill' ? 'Fill gaps' : "Replace what's there"}: {REFRESH_FIELDS.filter((f) => run.fields.includes(f)).map(inText).join(', ')}</p>
			</div>
			<div class="flex flex-wrap gap-2">
				{#if run.running}
					<button type="button" class="btn-outline" disabled={act.busy} onclick={stop}>Stop</button>
				{:else if detail.again.length}
					<button type="button" class="btn-primary" disabled={act.busy} onclick={again}>Try {plural(detail.again.length, 'book')} again</button>
				{/if}
				{#if detail.undoable.length && !run.running}
					<button type="button" class="btn-outline" disabled={act.busy} onclick={() => (asking = true)}>
						{undone ? `Undoing ${undone.at} of ${undone.of}…` : 'Undo all'}
					</button>
				{/if}
			</div>
		</div>
		{#if run.running}
			<div class="mt-4 h-1.5 overflow-hidden rounded bg-line" role="progressbar" aria-label="Books looked up" aria-valuemin="0" aria-valuemax="100" aria-valuenow={share}>
				<div class="h-full bg-accent transition-[width]" style="width:{Math.max(2, share)}%"></div>
			</div>
			<p class="mt-2 text-sm text-muted" role="status">{looked.toLocaleString()} of {plural(run.total, 'book')} looked up · {run.changed.toLocaleString()} changed</p>
			{#if !data.overview.available}<p class="mt-1 text-sm text-danger">The background worker isn't running. The rest is looked up once it is back.</p>{/if}
			<p class="mt-1 text-xs text-subtle">You can leave this page. New imports go first, and when a provider asks for a break the rest waits five minutes.</p>
		{/if}
	</section>

	<div class="mt-4">
		{#if act.error}<Notice kind="error">{act.error}</Notice>{/if}
		{#if done}<Notice kind="success">{done}</Notice>{/if}
		{#if failures.length}<Notice kind="error">{plural(failures.length, 'book')} could not be put back: {failures[0]}</Notice>{/if}
	</div>

	<nav class="mt-2 mb-4 flex flex-wrap gap-2" aria-label="Filter">
		{#each filters as f (f)}
			<a class="chip min-h-9 gap-1.5 text-sm {data.show === f ? '!border-accent !text-accent' : ''}" aria-current={data.show === f ? 'true' : undefined} data-sveltekit-noscroll
				href={withParams(page.url, { show: f === 'all' ? null : f, page: null })}>{LABELS[f]} <span class="tabular-nums opacity-70">{detail.counts[f]}</span></a>
		{/each}
	</nav>

	{#if detail.items.length}
		<ul class="divide-y divide-line/70 overflow-hidden rounded-card border border-line bg-surface">
			{#each detail.items as item (item.book.id)}
				{@const id = item.book.id}
				<li class="flex gap-3 px-4 py-3.5">
					<div class="w-11 shrink-0 sm:w-14"><Cover src={item.book.cover_url} alt="" title={item.book.title} author={item.book.authors[0] ?? ''} seed={id} /></div>
					<div class="min-w-0 flex-1">
						<p class="[overflow-wrap:anywhere]"><a class="font-medium hover:text-accent" href="{base}/book/{id}">{item.book.title}</a> <span class="text-sm text-muted">{item.book.authors.join(', ')}</span></p>
						<p class="mt-0.5 text-sm {item.outcome === 'applied' && !item.undone ? 'text-accent' : 'text-subtle'}">{outcome(item)}</p>
						{#if item.closest && (item.outcome === 'no_match' || item.outcome === 'unsure')}
							<p class="mt-0.5 text-sm [overflow-wrap:anywhere] text-subtle">Closest: {item.closest.title}{item.closest.authors.length ? ` · ${item.closest.authors.join(', ')}` : ''}{item.closest.provider ? ` (${item.closest.provider})` : ''}</p>
						{/if}
						<div class="flex flex-wrap items-center gap-x-5">
							{#if item.changes.length}
								<button type="button" class="flex min-h-9 items-center gap-1 text-sm text-accent hover:underline" aria-expanded={open === id} aria-label="{open === id ? 'Hide changes' : 'See changes'}: {item.book.title}" onclick={() => (open = open === id ? null : id)}>
									{open === id ? 'Hide changes' : 'See changes'}<Icon name="chevron_down" size={14} class={open === id ? 'rotate-180' : ''} />
								</button>
							{/if}
							{#if item.can_undo}
								<button type="button" class="min-h-9 text-sm text-accent hover:underline disabled:opacity-50" disabled={act.busy} aria-label="Undo: {item.book.title}" onclick={() => undo([id])}>Undo</button>
							{:else if item.outcome === 'no_match' || item.outcome === 'unsure'}
								<a class="flex min-h-9 items-center text-sm text-accent hover:underline" href="{base}/book/{id}/edit">Pick it by hand</a>
							{/if}
						</div>
						{#if open === id}
							<dl class="mt-1 grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm sm:grid-cols-[7rem_minmax(0,1fr)]">
								{#each item.changes as c (c.field)}
									{@const text = changeText(c)}
									<dt class="text-subtle">{FIELD_LABEL[c.field]}</dt>
									<dd class="min-w-0 [overflow-wrap:anywhere]">
										<span class="line-clamp-3">{text.now}</span>
										{#if text.before}<span class="line-clamp-2 text-subtle">Was: {text.before}</span>{/if}
										<span class="block text-xs text-subtle">{c.provider}</span>
									</dd>
								{/each}
							</dl>
						{/if}
					</div>
				</li>
			{/each}
		</ul>
		<Pager page={detail.page} pages={detail.pages} />
	{:else}
		<p class="rounded-xl border border-dashed border-line px-6 py-10 text-center text-sm text-muted">No books here.</p>
	{/if}

	{#if data.overview.runs.length > 1}
		<section class="mt-10" aria-labelledby="earlier-fetches">
			<h2 id="earlier-fetches" class="mb-3 font-serif text-xl">All fetches</h2>
			<ul class="divide-y divide-line/70 overflow-hidden rounded-card border border-line bg-surface text-sm">
				{#each data.overview.runs as r (r.id)}
					<li>
						<a class="flex flex-wrap items-baseline gap-x-3 px-4 py-3 hover:bg-surface-2" href="{base}/metadata/fetches?run={r.id}" aria-current={r.id === run.id ? 'true' : undefined}>
							<span class={r.id === run.id ? 'text-accent' : ''}>{plural(r.total, 'book')}, {r.changed.toLocaleString()} changed</span>
							<span class="text-subtle">{r.started_by} · {savedAgo(r.started_at)}{r.running ? ' · Running' : ''}</span>
						</a>
					</li>
				{/each}
			</ul>
		</section>
	{/if}

	<ConfirmDialog bind:open={asking} title="Undo this fetch?" confirmLabel="Undo all" onconfirm={() => undo(detail.undoable)}>
		{plural(detail.undoable.length, 'book')} get their old details back. Anything edited since stays as it is.
	</ConfirmDialog>
{/if}
