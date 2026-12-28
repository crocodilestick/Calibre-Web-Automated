<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { invalidate } from '$app/navigation';
	import { onDestroy } from 'svelte';
	import { admin, cwa, type CwaRun, type Schedule } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import { Task } from '$lib/task.svelte';
	import { jobLabel, runLabel } from '$lib/labels';

	let { data } = $props();

	// Nightly maintenance window (Calibre-Web's scheduled tasks).
	let schedule = $state<Schedule>($state.snapshot(data.schedule));
	let saved = $state<Schedule>($state.snapshot(data.schedule));
	const saveSchedule = new Task();
	const scheduleDirty = $derived(JSON.stringify(schedule) !== JSON.stringify(saved));

	async function submitSchedule() {
		// Only the settings: the API refuses the read-only fields it sends along.
		const { start_time, duration, tasks } = schedule;
		const result = await saveSchedule.run(() => admin.schedule.update({ start_time, duration, tasks }), 'Schedule saved.');
		if (result) {
			saved = $state.snapshot(result);
			schedule = $state.snapshot(result);
		}
	}

	// Upcoming CWA jobs.
	const jobTask = new Task();
	async function cancelJob(id: number) {
		if (await jobTask.run(() => cwa.jobs.cancel(id), 'Job cancelled.')) invalidate('admin:tasks');
	}

	// Library-wide runs; poll while one is running.
	const RUNS: { id: CwaRun; title: string; description: string }[] = [
		{ id: 'convert-library', title: 'Convert library', description: 'Convert every book to the target format set in CWA settings' },
		{ id: 'epub-fixer', title: 'EPUB fixer', description: 'Repair common EPUB problems across the whole library' }
	];
	const runTask = new Task();
	const running = $derived(Object.values(data.runs).some((r) => r?.state === 'running'));
	const timer = setInterval(() => running && invalidate('admin:tasks'), 3000);
	onDestroy(() => clearInterval(timer));

	async function run(id: CwaRun, action: 'start' | 'cancel') {
		await runTask.run(() => (action === 'start' ? cwa.runs.start(id) : cwa.runs.cancel(id)));
		invalidate('admin:tasks');
	}

	// A time without an offset is UTC.
	const when = (iso: string | null) => (iso ? new Date(/(Z|[+-]\d\d:?\d\d)$/.test(iso) ? iso : `${iso}Z`).toLocaleString() : '—');
	const hours = Array.from({ length: 24 }, (_, h) => h);
</script>

<svelte:head><title>Tasks · Admin</title></svelte:head>

<Section title="Upcoming jobs" description="Scheduled auto-sends and operations, soonest first">
	{#if jobTask.error}<Notice kind="error">{jobTask.error}</Notice>{/if}
	{#if data.jobs.items.length}
		<ul class="divide-y divide-line">
			{#each data.jobs.items as job (job.id)}
				<li class="flex flex-wrap items-center gap-x-4 gap-y-1 py-3">
					<span class="chip">{jobLabel(job.job_type)}</span>
					<span class="min-w-0 flex-1 truncate font-serif text-lg">{job.title ?? `Job #${job.id}`}</span>
					{#if job.username}<span class="text-sm text-muted">for {job.username}</span>{/if}
					<span class="text-sm text-muted tabular-nums">{when(job.run_at_utc)}</span>
					{#if job.state === 'scheduled'}
						<button class="btn-outline px-3 py-1" disabled={jobTask.busy} onclick={() => cancelJob(job.id)}>Cancel</button>
					{:else}
						<span class="chip">{runLabel(job.state)}</span>
					{/if}
				</li>
			{/each}
		</ul>
	{:else}
		<p class="py-4 text-sm text-muted">Nothing is scheduled.</p>
	{/if}
	<p class="mt-4 border-t border-line pt-3 text-sm text-muted">
		Duplicate scan:
		{#if data.jobs.duplicate_scan.running}<span class="text-accent">running now</span>
		{:else}next run {when(data.jobs.duplicate_scan.next_run)}{/if}
		{#if data.jobs.duplicate_scan.debounce_pending}· a scan after recent imports is pending{/if}
	</p>
</Section>

{#each RUNS as r (r.id)}
	{@const status = data.runs[r.id]}
	<Section title={r.title} description={r.description}>
		{#snippet actions()}
			{#if status?.state === 'running'}
				<button class="btn-outline" disabled={runTask.busy} onclick={() => run(r.id, 'cancel')}>Cancel</button>
			{:else}
				<button class="btn-primary" disabled={runTask.busy || running} onclick={() => run(r.id, 'start')}>Run now</button>
			{/if}
		{/snippet}
		{#if runTask.error}<Notice kind="error">{runTask.error}</Notice>{/if}
		{#if status}
			<p class="mb-2 text-sm">Status: <span class="chip {status.state === 'running' ? 'border-accent text-accent' : ''}">{runLabel(status.state)}</span></p>
			{#if status.log.length}
				<pre class="max-h-64 overflow-auto rounded-md bg-bg p-3 text-xs leading-relaxed text-muted">{status.log.join('\n')}</pre>
			{/if}
		{:else}
			<p class="text-sm text-muted">Status unavailable.</p>
		{/if}
	</Section>
{/each}

<Section title="Nightly maintenance" description="Housekeeping CWA does once a night. Work left when the time is up carries on the next night">
	{#snippet actions()}
		<button class="btn-primary" disabled={!scheduleDirty || saveSchedule.busy} onclick={submitSchedule}>{saveSchedule.busy ? 'Saving…' : 'Save'}</button>
	{/snippet}
	{#if !schedule.scheduler_available}<Notice>The scheduler is not available in this install.</Notice>{/if}
	{#if saveSchedule.error}<Notice kind="error">{saveSchedule.error}</Notice>{/if}
	{#if saveSchedule.done && !scheduleDirty}<Notice kind="success">{saveSchedule.done}</Notice>{/if}
	<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
		<label class="text-sm">Start at<WikiHelp label="Start at" />
			<select class="input mt-1" bind:value={schedule.start_time}>
				{#each hours as h (h)}<option value={h}>{String(h).padStart(2, '0')}:00</option>{/each}
			</select>
		</label>
		<label class="text-sm">Maximum duration (minutes)<WikiHelp label="Maximum duration (minutes)" />
			<input class="input mt-1" type="number" min="1" max="60" bind:value={schedule.duration} />
		</label>
	</div>
	<div class="mt-3">
		<Toggle bind:checked={schedule.tasks.generate_book_covers} label="Prepare book covers" hint="Makes the sizes the web app, Kobo and OPDS load, so covers open fast the first time" />
		<Toggle bind:checked={schedule.tasks.metadata_backup} label="Back up metadata" hint="Writes metadata.opf next to new and changed books. Restore Calibre database rebuilds from these files" />
		<Toggle bind:checked={schedule.tasks.reconnect} label="Reconnect to the Calibre database" hint="Only needed if you add custom columns in Calibre itself. Imports and a replaced metadata.db are picked up without it" />
	</div>
</Section>
