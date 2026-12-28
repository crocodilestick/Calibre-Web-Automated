<script lang="ts">
	// The Hardcover matches waiting for an admin. On the Review page and in Settings > Hardcover;
	// both load them under 'admin:hardcover'.
	import { invalidate } from '$app/navigation';
	import { page } from '$app/state';
	import { hardcover, type HardcoverCandidate, type HardcoverMatch, type HardcoverMatches } from '$api';
	import Pager from '$lib/components/Pager.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { withParams } from '$lib/paging';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { Task } from '$lib/task.svelte';
	import HardcoverMatchCard from './HardcoverMatchCard.svelte';

	let { list }: { list: HardcoverMatches } = $props();

	const task = new Task();
	let working = $state<{ match: number; what: string } | null>(null);
	let settled = $state(new Set<number>());
	let confirming = $state(false);

	// A settled card goes at once; the reloaded list fills the gap.
	const visible = $derived(list.items.filter((m) => !settled.has(m.id)));
	const matches = (n: number) => `${n} match${n === 1 ? '' : 'es'}`;

	async function refresh() {
		await invalidate('admin:hardcover');
		reviewQueue.refresh();
	}
	async function decide(m: HardcoverMatch, c?: HardcoverCandidate) {
		working = { match: m.id, what: c?.id ?? 'reject' };
		const done = c ? `Saved the Hardcover ID of “${c.title}” on “${m.book_title}”.` : `Rejected the matches for “${m.book_title}”.`;
		const r = await task.run(() => hardcover.review(m.id, c ? 'accept' : 'reject', c?.id), done);
		working = null;
		if (r) {
			settled = new Set(settled).add(m.id);
			refresh();
		}
	}
	async function rejectAll() {
		const r = await task.run(() => hardcover.rejectAll());
		if (r) {
			task.done = `Rejected ${matches(r.count)}.`;
			refresh();
		}
	}
</script>

<Section title="Matches to review" description="Books the Hardcover lookup wasn’t sure about. Accept the right one to save its Hardcover ID on your book">
	{#snippet actions()}
		{#if list.total}
			<button class="btn-outline" disabled={task.busy} onclick={() => (confirming = true)}>Reject all</button>
		{/if}
	{/snippet}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}
	<p class="text-sm text-muted">{list.total ? `${matches(list.total)} waiting` : 'No matches are waiting.'}</p>
</Section>

{#if visible.length}
	<ul class="mb-6 space-y-4" aria-label="Matches to review">
		{#each visible as m (m.id)}
			<HardcoverMatchCard match={m} disabled={task.busy} working={working?.match === m.id ? working.what : null}
				onaccept={(c) => decide(m, c)} onreject={() => decide(m)} />
		{/each}
	</ul>
{/if}
{#if list.items.length}
	<div class="mb-6"><Pager page={list.page} pages={list.pages} /></div>
{:else if list.total}
	<p class="mb-6 text-center text-sm"><a class="text-accent" href={withParams(page.url, { page: null })}>Back to the first page</a></p>
{/if}

<ConfirmDialog bind:open={confirming} title="Reject {matches(list.total)}?" confirmLabel="Reject all" danger onconfirm={rejectAll}>
	Every waiting match is rejected, on all pages, and these Hardcover books won’t be proposed for them again. No book is changed.
</ConfirmDialog>
