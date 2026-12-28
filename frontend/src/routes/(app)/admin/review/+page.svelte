<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { REVIEW_FLAGS, review, type ReviewAction, type ReviewBulkResult } from '$api';
	import Pager from '$lib/components/Pager.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import ReviewRow from '$lib/components/admin/review/ReviewRow.svelte';
	import { FLAG_LABELS } from '$lib/components/admin/review/labels';
	import { withParams } from '$lib/paging';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();
	const list = $derived(data.list);
	const reviewed = $derived(data.state === 'reviewed');
	const counts = $derived(list.counts);

	let open = $state<number | null>(null);
	let selected = $state(new Set<number>());
	let done = $state('');
	let failures = $state<string[]>([]);

	// Another filter, tab or page: a selection you can no longer see must not be acted on.
	$effect(() => {
		page.url.search;
		open = null;
		selected = new Set();
	});

	// Fetches finish in the background: look again now and then while one is under way.
	const fetching = $derived(list.items.some((i) => i.fetching));
	$effect(() => {
		if (!fetching) return;
		const timer = setInterval(() => {
			if (!document.hidden && open === null) invalidate('admin:review');
		}, 15_000);
		return () => clearInterval(timer);
	});

	function settled(message: string) {
		done = message;
		failures = [];
		open = null;
		selected = new Set();
		invalidate('admin:review');
		reviewQueue.refresh();
	}
	function select(id: number, on: boolean) {
		const next = new Set(selected);
		if (on) next.add(id);
		else next.delete(id);
		selected = next;
	}
	const allSelected = $derived(list.items.length > 0 && list.items.every((i) => selected.has(i.book_id)));

	const bulkTask = new Task();
	let confirming = $state(false);
	const books = (n: number) => `${n} book${n === 1 ? '' : 's'}`;
	const DONE: Record<ReviewAction, (n: number) => string> = {
		approve: (n) => `Approved ${books(n)}.`,
		restore: (n) => `Put the file’s values back on ${books(n)}. They are still waiting for review.`,
		apply_match: (n) => `Used the closest match for ${books(n)}. They are still waiting for review.`
	};
	async function bulk(call: () => Promise<ReviewBulkResult>) {
		const titles = new Map(list.items.map((i) => [i.book_id, i.book.title]));
		const r = await bulkTask.run(call);
		if (!r) return;
		settled(DONE[r.action](r.count));
		failures = r.failed.map((f) => `${titles.get(f.id) ?? f.id}: ${f.message}`);
	}
	const run = (action: ReviewAction) => bulk(() => review.bulk(action, [...selected]));
	const chosen = $derived(list.items.filter((i) => selected.has(i.book_id)));
	const unflagged = $derived(counts?.ready ?? 0);

	const filters = $derived(
		counts
			? [
					{ key: 'all', label: 'All', count: counts.all },
					{ key: 'flagged', label: 'Needs a look', count: counts.flagged },
					...REVIEW_FLAGS.map((f) => ({ key: f as string, label: FLAG_LABELS[f], count: counts[f] }))
				].filter((f) => f.key === 'all' || f.count || f.key === data.show)
			: []
	);
	const href = (key: string) => withParams(page.url, { show: key === 'all' ? null : key, page: null });
</script>

<svelte:head><title>Review · Admin</title></svelte:head>

<Section title={reviewed ? 'Reviewed' : 'New books'}
	description={reviewed
		? 'Books approved in the last 30 days. Open one to go back to the file’s values, or to the fetched ones'
		: reviewQueue.holding
			? 'New books, hidden from everyone until you approve them. Check their metadata first'
			: 'Books that arrived through the ingest folder, an upload or a request. Check their metadata, then approve them'}>
	{#snippet actions()}
		{#if !reviewed && unflagged}
			<button class="btn-primary" disabled={bulkTask.busy} onclick={() => (confirming = true)}>Approve {unflagged} without flags</button>
		{/if}
	{/snippet}
	{#if done}<Notice kind="success">{done}</Notice>{/if}
	{#if bulkTask.error}<Notice kind="error">{bulkTask.error}</Notice>{/if}
	{#if failures.length}
		<Notice kind="error">
			{#each failures as f, i (i)}<span class="block">{f}</span>{/each}
		</Notice>
	{/if}
	{#if reviewed}
		<p class="text-sm text-muted">{books(list.total)}</p>
	{:else if counts?.all}
		<nav class="flex flex-wrap gap-2" aria-label="Filter">
			{#each filters as f (f.key)}
				<a class="filter" href={href(f.key)} aria-current={data.show === f.key ? 'true' : undefined}>
					{f.label} <span class="tabular-nums opacity-70">{f.count}</span>
				</a>
			{/each}
		</nav>
	{:else}
		<p class="text-sm text-muted">New books show up here as they come in, for 30 days. Books already in your library stay off this list.
			{#if !reviewQueue.holding}To keep new books hidden until you approve them, turn on holding in <a class="text-accent" href="{base}/admin/import">Import settings</a>.{/if}</p>
	{/if}
</Section>

{#if list.items.length}
	{#if !reviewed}
		<div class="bar" class:active={selected.size > 0} role="group" aria-label="Selected books">
			<label class="flex min-h-9 cursor-pointer items-center gap-3 text-sm">
				<input type="checkbox" class="size-4 accent-[var(--color-accent)]" checked={allSelected}
					onchange={(e) => (selected = e.currentTarget.checked ? new Set(list.items.map((i) => i.book_id)) : new Set())} />
				{selected.size ? `${selected.size} selected` : 'Select this page'}
			</label>
			{#if selected.size}
				<button class="btn-primary" disabled={bulkTask.busy} onclick={() => run('approve')}>{bulkTask.busy ? 'Working…' : 'Approve'}</button>
				{#if chosen.some((i) => i.changed.length)}
					<button class="btn-outline" disabled={bulkTask.busy} onclick={() => run('restore')}>Use file values</button>
				{/if}
				{#if chosen.every((i) => i.match?.closest)}
					<button class="btn-outline" disabled={bulkTask.busy} onclick={() => run('apply_match')}>Use closest match</button>
				{/if}
			{/if}
		</div>
	{/if}
	<ul class="space-y-3">
		{#each list.items as item (item.book_id)}
			<ReviewRow {item} open={open === item.book_id} selected={selected.has(item.book_id)}
				ontoggle={() => (open = open === item.book_id ? null : item.book_id)}
				onselect={reviewed ? undefined : (on) => select(item.book_id, on)} onsettled={settled} />
		{/each}
	</ul>
	<Pager page={list.page} pages={list.pages} />
{:else if list.total}
	<p class="py-10 text-center text-sm"><a class="text-accent" href={withParams(page.url, { page: null })}>Back to the first page</a></p>
{:else}
	<p class="py-10 text-center font-serif text-lg text-muted">
		{reviewed ? 'Nothing approved in the last 30 days' : counts?.all ? 'No books with this flag' : 'Every new book has been reviewed'}
	</p>
{/if}

<ConfirmDialog bind:open={confirming} title="Approve {books(unflagged)}?" confirmLabel="Approve" onconfirm={() => bulk(() => review.approveUnflagged())}>
	Every waiting book without a flag whose metadata has arrived, on all pages. You can still change them from the Reviewed tab for 30 days.
</ConfirmDialog>

<style>
	.filter {
		border: 1px solid var(--color-line);
		border-radius: 3px;
		padding: 0.3rem 0.7rem;
		font-size: 0.875rem;
		color: var(--color-muted);
	}
	.filter:hover {
		color: var(--color-accent);
	}
	.filter[aria-current] {
		border-color: var(--color-accent);
		color: var(--color-accent);
		background: var(--color-accent-soft);
	}
	.bar {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.6rem;
		margin-bottom: 0.75rem;
		padding: 0.35rem 0.9rem;
		color: var(--color-muted);
	}
	.bar.active {
		position: sticky;
		top: 4.5rem;
		z-index: 10;
		border-radius: 3px;
		background: var(--color-surface-2);
		color: var(--color-fg);
	}
</style>
