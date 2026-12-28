<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { base } from '$app/paths';
	import { invalidate } from '$app/navigation';
	import { onDestroy, untrack } from 'svelte';
	import { hardcover, type HardcoverAutoFetchStatus, type HardcoverMatch } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import HardcoverMatches from '$lib/components/admin/review/HardcoverMatches.svelte';
	import { Task } from '$lib/task.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import CwaSchedule from '$lib/components/admin/cwa/CwaSchedule.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';
	import { NUMBERS } from '$lib/cwa-settings';

	let { data } = $props();
	const list = $derived(data.list);

	const form = new CwaForm(untrack(() => data.settings));
	const config = new ConfigForm(untrack(() => data.config));
	const tokenMissing = $derived(!form.saved.hardcover_token_available);
	const autoOff = $derived(tokenMissing || !form.bool('hardcover_auto_fetch_enabled'));

	const refresh = () => invalidate('admin:hardcover');

	// Auto-fetch status: seeded by the load, polled while a run is queued or running.
	let polled = $state<HardcoverAutoFetchStatus | null>(null);
	const status = $derived(polled ?? data.status);
	$effect(() => {
		data.status;
		polled = null;
	});
	const configured = $derived(status.hardcover_configured && list.hardcover_configured);

	const fetchTask = new Task();
	async function runAutoFetch() {
		const r = await fetchTask.run(() => hardcover.autoFetch(), 'Auto-fetch queued. It runs in the background.');
		if (r) polled = r;
	}
	const stopTask = new Task();
	async function stopAutoFetch() {
		const r = await stopTask.run(() => hardcover.stop(), 'Stopping after the current book.');
		if (r) polled = r;
	}
	const timer = setInterval(async () => {
		if (!status.running) return;
		try {
			const next = await hardcover.status();
			polled = next;
			if (!next.running) refresh();
		} catch {
			/* keep the last known status */
		}
	}, 4000);
	onDestroy(() => clearInterval(timer));

	let undoing = $state<number | null>(null);
	const undoTask = new Task();
	async function undo(m: HardcoverMatch) {
		undoing = m.id;
		const r = await undoTask.run(() => hardcover.review(m.id, 'undo'), `Took the Hardcover ID off ${m.book_title}.`);
		undoing = null;
		if (r) refresh();
	}

	const pct = (n: number | null) => (n === null ? null : Math.round(n * 100));
	const STATUS_LABEL: Record<string, string> = {
		waiting: 'Queued',
		running: 'Running',
		finished: 'Finished',
		failed: 'Failed',
		ended: 'Stopped',
		cancelled: 'Cancelled',
		unknown: 'Unknown'
	};
</script>

<svelte:head><title>Hardcover · Admin</title></svelte:head>

<Section title="Hardcover auto-fetch" description="Search Hardcover for books without a Hardcover ID; confident matches are applied, the rest wait below">
	{#snippet actions()}
		{#if status.running}
			<button class="btn-outline" disabled={stopTask.busy} onclick={stopAutoFetch}>Stop</button>
		{/if}
		<button class="btn-primary" disabled={!configured || fetchTask.busy || status.running} onclick={runAutoFetch}>
			{status.running ? 'Running…' : fetchTask.busy ? 'Starting…' : 'Run auto-fetch'}
		</button>
	{/snippet}
	{#if !configured}
		<Notice kind="error">
			Hardcover isn’t configured. Add an API token in <a class="underline" href="{base}/admin/metadata">Metadata</a> (the wrench next to Hardcover)
			or set the HARDCOVER_TOKEN environment variable.
		</Notice>
	{/if}
	{#if fetchTask.error}<Notice kind="error">{fetchTask.error}</Notice>{/if}
	{#if stopTask.error}<Notice kind="error">{stopTask.error}</Notice>{/if}
	{#if stopTask.done && status.running}<Notice kind="success">{stopTask.done}</Notice>{/if}
	{#if fetchTask.done && !status.task}<Notice kind="success">{fetchTask.done}</Notice>{/if}
	{#if status.task}
		{@const t = status.task}
		<div class="rounded-md border border-line bg-surface-2 px-4 py-3 text-sm">
			<div class="flex flex-wrap items-baseline justify-between gap-2">
				<span class="font-serif text-base">{STATUS_LABEL[t.status] ?? t.status}</span>
				<span class="text-xs text-subtle">started by {t.user}{t.added ? ` · ${new Date(t.added).toLocaleString()}` : ''}</span>
			</div>
			{#if status.running}
				<div class="mt-2 h-1.5 overflow-hidden rounded bg-line" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(t.progress * 100)}>
					<div class="h-full bg-accent transition-[width]" style="width:{Math.max(3, t.progress * 100)}%"></div>
				</div>
			{/if}
			<p class="mt-2 text-muted">
				{t.books_processed} processed · {t.auto_matched} matched · {t.queued_for_review} for review · {t.skipped_no_results} not found{t.errors ? ` · ${t.errors} errors` : ''}
			</p>
			{#if t.error}<p class="mt-1 text-danger">{t.error}</p>{/if}
		</div>
	{:else}
		<p class="text-sm text-muted">No auto-fetch has run yet. Its schedule is set below.</p>
	{/if}
</Section>

<CwaSection {form} title="Auto-fetch schedule" description="When auto-fetch runs on its own, and how sure a match must be"
	keys={['hardcover_auto_fetch_enabled', 'hardcover_auto_fetch_schedule', 'hardcover_auto_fetch_schedule_day', 'hardcover_auto_fetch_schedule_hour',
		'hardcover_auto_fetch_min_confidence']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<div class="sm:col-span-2">
			<CwaToggle {form} key="hardcover_auto_fetch_enabled" label="Scheduled auto-fetch" hint="Search Hardcover for books without an ID on the schedule below. Confident matches are applied; the rest are queued for review." disabled={tokenMissing} />
		</div>
		<CwaSchedule {form} key="hardcover_auto_fetch_schedule" label="Run schedule" hint="You can also start it by hand above." disabled={autoOff} />
		<label class="block text-sm">
			<span class="flex items-baseline justify-between"><span>Minimum confidence<WikiHelp label="Minimum confidence" /></span>
				<span class="font-mono text-accent tabular-nums">{Number(form.values.hardcover_auto_fetch_min_confidence ?? 0).toFixed(2)}</span></span>
			<input type="range" class="mt-2 w-full accent-[var(--color-accent)]" name="hardcover_auto_fetch_min_confidence"
				min={NUMBERS.hardcover_auto_fetch_min_confidence.min} max={NUMBERS.hardcover_auto_fetch_min_confidence.max}
				step={NUMBERS.hardcover_auto_fetch_min_confidence.step} value={form.values.hardcover_auto_fetch_min_confidence as number}
				disabled={tokenMissing} oninput={(e) => form.set('hardcover_auto_fetch_min_confidence', e.currentTarget.valueAsNumber)} />
			<span class="flex justify-between text-xs text-subtle"><span>0.50 more matches</span><span>1.00 more accurate</span></span>
			<span class="mt-1 block text-xs text-subtle">The same title and author at or above this score are applied; anything else is queued for review. Default 0.85.</span>
		</label>
	</div>
</CwaSection>

<ConfigNotices form={config} />
<CwaSection form={config} title="From Kobo to Hardcover" description="For everyone who added their own Hardcover token in their profile"
	keys={['features.hardcover_sync', 'features.hardcover_annotations_sync']}>
	<div class="divide-y divide-line">
		<CwaToggle form={config} key="features.hardcover_sync" label="Send reading progress" hint="What you read on a Kobo shows up on your Hardcover profile." />
		<CwaToggle form={config} key="features.hardcover_annotations_sync" label="Send highlights and notes" hint="Highlights made on a Kobo are added to the book on Hardcover." />
	</div>
	<p class="mt-3 text-sm text-muted">Both need Kobo sync, which is under <a class="text-accent hover:underline" href="{base}/admin/kobo">Kobo</a>.</p>
</CwaSection>

<HardcoverMatches {list} />

{#if data.applied.total}
	<Section title="Applied automatically" description="The latest IDs the auto-fetch was sure about. Undo takes the ID off the book, and that match won’t come back">
		{#if undoTask.error}<Notice kind="error">{undoTask.error}</Notice>{/if}
		{#if undoTask.done}<Notice kind="success">{undoTask.done}</Notice>{/if}
		<ul class="divide-y divide-line text-sm">
			{#each data.applied.items as m (m.id)}
				{@const c = m.candidates[0]}
				<li class="flex flex-wrap items-center gap-x-4 gap-y-1 py-2">
					<div class="min-w-0 flex-1 basis-56">
						<a href="{base}/book/{m.book_id}" class="font-serif text-base hover:text-accent">{m.book_title}</a>
						<p class="text-xs text-muted">{m.book_authors}</p>
					</div>
					{#if c}
						<div class="min-w-0 flex-1 basis-56">
							{#if c.url}<a class="text-accent" href={c.url} target="_blank" rel="noopener noreferrer">{c.title} ↗</a>{:else}{c.title}{/if}
							<p class="text-xs text-subtle">{c.authors.join(', ')}{c.confidence !== null ? ` · ${pct(c.confidence)}%` : ''}</p>
						</div>
					{/if}
					<button class="btn-ghost px-3 py-1" disabled={undoTask.busy} onclick={() => undo(m)}>
						{undoing === m.id ? 'Undoing…' : 'Undo'}
					</button>
				</li>
			{/each}
		</ul>
		{#if data.applied.total > data.applied.items.length}
			<p class="text-xs text-subtle">Showing the latest {data.applied.items.length} of {data.applied.total}.</p>
		{/if}
	</Section>
{/if}
