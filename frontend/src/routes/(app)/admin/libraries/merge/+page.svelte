<script lang="ts">
	import { onDestroy } from 'svelte';
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { libraryMerge, type MergeCheck } from '$lib/api/libraryMerge';
	import LibraryPicker from '$lib/components/LibraryPicker.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import PathPicker from '$lib/components/admin/PathPicker.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { formatBytes } from '$lib/format';
	import { Task } from '$lib/task.svelte';
	import { bookCount } from '../../../shelves/shelf-sorts';

	let { data } = $props();

	// svelte-ignore state_referenced_locally
	let job = $state(data.job);
	let folder = $state('');
	let browsing = $state(false);
	let found = $state<MergeCheck | null>(null);
	let into = $state<number[]>();
	let keepBoth = $state(false);
	let columns = $state(true);
	const look = new Task();
	const act = new Task();

	const running = $derived(!!job && ['queued', 'running', 'cancel_requested'].includes(job.state));
	const percent = $derived(Math.round((job?.progress ?? 0) * 100));
	/** How many come in as new books; the others only get formats they lack. */
	const fresh = $derived(found ? found.books - (keepBoth ? 0 : found.here) : 0);
	const tooBig = $derived(!!found && fresh > 0 && found.bytes > found.free);

	async function check() {
		found = null;
		found = (await look.run(() => libraryMerge.check(folder))) ?? null;
	}
	async function start() {
		const from = found;
		if (!from) return;
		const r = await act.run(() =>
			libraryMerge.start({ folder: from.folder, libraries: into, keep_both: keepBoth, columns: columns && from.new_columns.length > 0 })
		);
		if (!r) return;
		job = r.job;
		found = null;
	}
	async function stop() {
		const r = await act.run(() => libraryMerge.stop());
		if (r) job = r.job;
	}

	let timer: ReturnType<typeof setInterval> | undefined;
	$effect(() => {
		if (!running) return;
		timer = setInterval(async () => {
			try {
				job = (await libraryMerge.get()).job;
				if (!running) invalidate('app:session');
			} catch {
				// The server may be busy or restarting: asked again in a moment.
			}
		}, 2000);
		return () => clearInterval(timer);
	});
	onDestroy(() => clearInterval(timer));
</script>

<svelte:head><title>Another Calibre library · Admin</title></svelte:head>

{#if job && running}
	<Section title="Copying {job.folder}" description="You can leave this page and keep using CWA.">
		<p class="text-sm" role="status">{job.state === 'cancel_requested' ? 'Stopping…' : job.message || 'Waiting for the worker…'}</p>
		<div class="mt-2 h-1.5 overflow-hidden rounded bg-line" role="progressbar" aria-label="Copying books" aria-valuemin="0" aria-valuemax="100" aria-valuenow={percent}>
			<div class="h-full bg-accent transition-[width]" style="width:{Math.max(2, percent)}%"></div>
		</div>
		<button type="button" class="btn-outline mt-4" disabled={act.busy || job.state === 'cancel_requested'} onclick={stop}>Stop</button>
		{#if act.error}<Notice kind="error">{act.error}</Notice>{/if}
	</Section>
{:else}
	{#if job?.state === 'done' && job.result}
		{@const r = job.result}
		<Section title="Done: {job.folder}">
			<ul class="text-sm">
				<li>{bookCount(r.added)} copied</li>
				{#if r.formats}<li>{bookCount(r.formats)} you had got formats they lacked</li>{/if}
				{#if r.here}<li>{bookCount(r.here)} you had already</li>{/if}
				{#if r.problems}<li class="text-danger">{bookCount(r.problems)} with a problem</li>{/if}
			</ul>
			{#if r.added}<p class="mt-2 text-xs text-subtle">Copied books keep the date they were added to the other library, so they may not be at the top when you sort by date added.</p>{/if}
			{#if r.columns.length}
				<p class="mt-2 text-xs text-subtle">New custom columns: {r.columns.join(', ')}. They show up after a restart, under <a class="text-accent underline" href="{base}/admin/server">Server</a>.</p>
			{/if}
			{#if r.first_problems.length}
				<details class="mt-3 text-sm">
					<summary class="cursor-pointer">What went wrong</summary>
					<ul class="mt-2 max-h-72 space-y-1 overflow-y-auto text-xs text-muted">
						{#each r.first_problems as p, i (i)}<li><span class="text-fg">{p.title}</span>: {p.problem}</li>{/each}
					</ul>
				</details>
			{/if}
		</Section>
	{:else if job?.state === 'cancelled'}
		<Notice kind="info">Stopped. The books copied so far are in. Start again with the same folder to get the rest.</Notice>
	{:else if job && (job.state === 'failed' || job.state === 'dead')}
		<Notice kind="error">Copying {job.folder} stopped: {job.error || 'unknown error'}</Notice>
	{/if}

	<Section
		title="Another Calibre library"
		description="Copies the books of a second Calibre library into CWA, with their metadata, covers, custom columns and dates. The other library is only read."
	>
		<form
			class="text-sm"
			onsubmit={(e) => {
				e.preventDefault();
				check();
			}}
		>
			<label for="merge-folder">Folder of the other library<WikiHelp label="Folder of the other library" /></label>
			<div class="mt-1 flex flex-wrap gap-2">
				<input id="merge-folder" class="input min-w-0 flex-1 basis-56 font-mono" autocomplete="off" spellcheck="false" bind:value={folder} oninput={() => (found = null)} />
				<button type="button" class="btn-outline shrink-0" onclick={() => (browsing = true)}>Browse</button>
				<button class="btn-primary shrink-0" disabled={look.busy || !folder.trim()}>{look.busy ? 'Looking…' : 'Look inside'}</button>
			</div>
			<p class="mt-1 text-xs text-subtle">The one that holds metadata.db. In Docker, mount it into the container first; read-only is fine.</p>
		</form>
		{#if look.error}<Notice kind="error">{look.error}</Notice>{/if}

		{#if found}
			<div class="mt-5 space-y-4 border-t border-line pt-4">
				<div class="text-sm" role="status">
					<p>{bookCount(found.books)}, {formatBytes(found.bytes)}. {!found.here ? 'CWA has none of them yet.' : found.here < found.books ? `CWA seems to have ${found.here.toLocaleString()} of them already.` : 'CWA seems to have all of them already.'}</p>
					{#if found.missing_files}<p class="mt-1 text-danger">The files of {bookCount(found.missing_files)} aren’t there, so those are left out. Is the whole library mounted?</p>{/if}
					{#if tooBig}<p class="mt-1 text-danger">There may not be enough room: {formatBytes(found.free)} free.</p>{/if}
					{#if found.other_columns.length}<p class="mt-1 text-muted">Your library uses these custom columns for something else, so their values stay behind: {found.other_columns.join(', ')}.</p>{/if}
				</div>
				<LibraryPicker bind:value={into} />
				<div>
					<Toggle
						bind:checked={keepBoth}
						label="Keep both when CWA has the book already"
						hint="Off: your book stays as it is and only gets formats it lacks. The same author and title count as the same book."
					/>
					{#if found.new_columns.length}
						<Toggle bind:checked={columns} label="Create missing custom columns" hint="Your library doesn’t have: {found.new_columns.join(', ')}." />
					{/if}
				</div>
				<button type="button" class="btn-primary" disabled={act.busy || !found.books} onclick={start}>{act.busy ? 'Starting…' : found.books && !fresh ? 'Add missing formats' : `Copy ${bookCount(fresh)}`}</button>
				{#if act.error}<Notice kind="error">{act.error}</Notice>{/if}
			</div>
		{/if}
	</Section>
{/if}

<PathPicker
	bind:open={browsing}
	title="Choose: Folder of the other library"
	start={folder}
	folder
	onpick={(path) => {
		folder = path;
		check();
	}}
/>
