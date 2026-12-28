<script lang="ts">
	// Settings > Metadata > Repair: look up the books already in the library that lack something.
	// Only fills in what is missing, whatever the setting for new books says.
	import { onDestroy, onMount } from 'svelte';
	import { base } from '$app/paths';
	import { metadataGaps, type MetadataGaps } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { Task } from '$lib/task.svelte';

	const POLL_MS = 4000;

	let status = $state<MetadataGaps | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let gone = false;
	const load = new Task();
	const act = new Task();

	const run = $derived(status?.run ?? null);
	const books = (n: number) => `${n.toLocaleString()} ${n === 1 ? 'book' : 'books'}`;
	const share = $derived(run?.total ? Math.min(100, Math.round((run.tried / run.total) * 100)) : 0);

	function show(next: MetadataGaps | undefined) {
		if (gone) return;
		if (next) status = next;
		clearTimeout(timer);
		if (status?.run?.running) timer = setTimeout(refresh, POLL_MS);
	}
	async function refresh() {
		show(await load.run(() => metadataGaps.get()));
	}
	onMount(refresh);
	onDestroy(() => {
		gone = true;
		clearTimeout(timer);
	});
</script>

<Section title="Books with missing details" description="Look up the books missing a cover, description, author, publisher, date or tags. What a book already has stays as it is.">
	{#snippet actions()}
		{#if run?.running}
			<button type="button" class="btn-outline" disabled={act.busy || run.stopping} onclick={async () => show(await act.run(metadataGaps.stop))}>
				{run.stopping ? 'Stopping…' : 'Stop'}
			</button>
		{:else if status?.waiting}
			<button type="button" class="btn-primary" disabled={act.busy || !status.available} onclick={async () => show(await act.run(metadataGaps.start))}>
				{act.busy ? 'Starting…' : `Fetch for ${books(status.waiting)}`}
			</button>
		{/if}
	{/snippet}
	{#if act.error || load.error}<Notice kind="error">{act.error || load.error}</Notice>{/if}
	{#if run?.running}
		<div class="h-1.5 overflow-hidden rounded bg-line" role="progressbar" aria-label="Books looked up" aria-valuemin="0" aria-valuemax="100" aria-valuenow={share}>
			<div class="h-full bg-accent transition-[width]" style="width:{Math.max(2, share)}%"></div>
		</div>
		<p class="mt-2 text-sm text-muted">{run.tried.toLocaleString()} of {books(run.total)} looked up · {run.filled.toLocaleString()} filled in</p>
		<p class="mt-1 text-xs text-subtle">You can leave this page. New imports go first.</p>
	{:else if status}
		<p class="text-sm text-muted">
			{#if status.waiting}
				{books(status.waiting)} {status.waiting === 1 ? 'is' : 'are'} missing something. Which details count is up to the <a class="text-accent hover:underline" href="{base}/admin/metadata">fields to fetch</a>.
			{:else}
				Nothing to look up right now.
			{/if}
			{#if run && run.tried}Last run: {books(run.tried)} looked up, {run.filled.toLocaleString()} filled in.{/if}
		</p>
		{#if run?.tried}<p class="mt-1 text-xs text-subtle">Books looked up without luck are left alone for 30 days.</p>{/if}
		{#if !status.available}<p class="mt-1 text-xs text-subtle">The background worker isn't running, so nothing can be fetched right now.</p>{/if}
	{:else if !load.error}
		<p class="text-sm text-subtle">Counting…</p>
	{/if}
</Section>
