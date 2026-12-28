<script lang="ts">
	import { untrack } from 'svelte';
	import { maintenance, type MaintenanceMessage } from '$api';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { Task } from '$lib/task.svelte';
	import CwaSchedule from '$lib/components/admin/cwa/CwaSchedule.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { CwaForm } from '$lib/cwa-form.svelte';

	let { data } = $props();
	const form = new CwaForm(untrack(() => data.settings));

	type ActionKey = 'backup' | 'reconnect' | 'thumbnails' | 'duplicates';
	interface Action {
		key: ActionKey;
		label: string;
		busyLabel: string;
		about: string;
		/** Asks first in a ConfirmDialog. */
		confirm?: string;
		call: () => Promise<MaintenanceMessage>;
	}

	const ACTIONS: Record<ActionKey, Action> = {
		backup: {
			key: 'backup',
			label: 'Queue metadata backup',
			busyLabel: 'Queuing…',
			about: 'Marks every book so its metadata.opf is rewritten next to the book files. Runs as a background task; follow it under Tasks.',
			call: maintenance.metadataBackup
		},
		reconnect: {
			key: 'reconnect',
			label: 'Reconnect database',
			busyLabel: 'Reconnecting…',
			about: 'Drops and reopens the connection to metadata.db, so changes made to the library outside CWA show up without a restart.',
			confirm: 'Open pages and running requests may briefly fail while the connection is reopened.',
			call: maintenance.reconnectDb
		},
		thumbnails: {
			key: 'thumbnails',
			label: 'Refresh thumbnails',
			busyLabel: 'Starting…',
			about: 'Regenerates the cached cover thumbnails for every book with a cover. Can take a few minutes on a large library.',
			call: maintenance.refreshThumbnails
		},
		duplicates: {
			key: 'duplicates',
			label: 'Invalidate duplicate cache',
			busyLabel: 'Invalidating…',
			about: 'Forgets the cached duplicate groups; they are rebuilt the next time duplicates are checked.',
			call: maintenance.invalidateDuplicates
		}
	};

	const tasks: Record<ActionKey, Task> = {
		backup: new Task(),
		reconnect: new Task(),
		thumbnails: new Task(),
		duplicates: new Task()
	};
	const results = $state<Partial<Record<ActionKey, string>>>({});

	let asking = $state<Action | null>(null);
	let confirmOpen = $state(false);

	async function run(action: Action) {
		results[action.key] = '';
		const r = await tasks[action.key].run(action.call);
		if (r) results[action.key] = r.message;
	}

	function start(action: Action) {
		if (action.confirm) {
			asking = action;
			confirmOpen = true;
		} else run(action);
	}

	// Recovery: typed word, then a second confirmation.
	const restore = new Task();
	let restoreWord = $state('');
	let restoreConfirmOpen = $state(false);
	let restoreResult = $state('');
	const restoreArmed = $derived(restoreWord === 'RESTORE');

	async function runRestore() {
		restoreResult = '';
		const r = await restore.run(() => maintenance.restoreCalibreDb(restoreWord));
		if (r) {
			restoreResult = r.message;
			restoreWord = '';
		}
	}

	const CURRENT_LOGS = [
		{ name: 'main', label: 'Calibre-Web log', about: 'The application log, rotated parts joined.' },
		{ name: 'access', label: 'Access log', about: 'HTTP requests, when access logging is on.' },
		{ name: 'convert-library', label: 'Convert Library', about: 'The current or last run.' },
		{ name: 'epub-fixer', label: 'EPUB Fixer', about: 'The current or last run.' }
	];
	const archived = $derived(data.logs.filter((l) => l.kind === 'archive'));

	function size(bytes: number) {
		if (bytes < 1024) return `${bytes} B`;
		if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
		return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
	}
	function when(iso: string) {
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
	}
</script>

<svelte:head><title>Maintenance · Admin</title></svelte:head>

{#snippet actionRow(action: Action)}
	{@const task = tasks[action.key]}
	<li class="flex flex-col gap-3 border-b border-line/60 py-4 last:border-b-0 sm:flex-row sm:items-start sm:justify-between">
		<div class="min-w-0 sm:max-w-[60ch]">
			<h3 class="font-medium">{action.label}</h3>
			<p class="mt-1 text-sm text-muted">{action.about}</p>
			{#if task.error}<p role="alert" class="mt-2 text-sm text-danger">{task.error}</p>{/if}
			{#if results[action.key]}<p role="status" class="mt-2 text-sm text-success">{results[action.key]}</p>{/if}
		</div>
		<button class="btn-outline shrink-0 self-start" disabled={task.busy} aria-busy={task.busy} onclick={() => start(action)}>
			{task.busy ? action.busyLabel : action.label}
		</button>
	</li>
{/snippet}

<Section title="Library" description="Keep the Calibre library and CWA's view of it in step">
	<ul>
		{@render actionRow(ACTIONS.backup)}
		{@render actionRow(ACTIONS.reconnect)}
	</ul>
</Section>

<CwaSection {form} title="Hidden book cleanup" description="Remove hidden-book entries whose book no longer exists, so hidden counts stay right"
	keys={['archived_cleanup_enabled', 'archived_cleanup_schedule', 'archived_cleanup_schedule_day', 'archived_cleanup_schedule_hour']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<div class="sm:col-span-2"><CwaToggle {form} key="archived_cleanup_enabled" label="Scheduled cleanup" /></div>
		<CwaSchedule {form} key="archived_cleanup_schedule" label="Cleanup schedule" hint="Default: daily at 03:00." disabled={!form.bool('archived_cleanup_enabled')} />
	</div>
</CwaSection>

<Section title="Caches" description="Throw away derived data so it is rebuilt from the library">
	<ul>
		{@render actionRow(ACTIONS.thumbnails)}
		{@render actionRow(ACTIONS.duplicates)}
	</ul>
</Section>

<Section title="Diagnostics" description="Attach this to a bug report">
	<div class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
		<div class="min-w-0 sm:max-w-[60ch]">
			<h3 class="font-medium">Debug pack</h3>
			<p class="mt-1 text-sm text-muted">
				A zip of the current settings, library versions and the Calibre-Web and access logs. Settings can include
				paths and host names: look it over before sharing it publicly.
			</p>
		</div>
		<a class="btn-outline shrink-0 self-start" href={maintenance.debugPackUrl()} download>Download zip</a>
	</div>
</Section>

<Section title="Logs" description="Download whole log files; the Logs tab shows their latest lines">
	<ul class="grid grid-cols-1 gap-3 sm:grid-cols-2">
		{#each CURRENT_LOGS as l (l.name)}
			<li class="flex items-center justify-between gap-3 rounded-md border border-line bg-surface-2 px-3 py-2.5">
				<div class="min-w-0">
					<p class="text-sm font-medium">{l.label}</p>
					<p class="text-xs text-muted">{l.about}</p>
				</div>
				{#if data.current.includes(l.name)}
					<a class="btn-ghost shrink-0" href={maintenance.logUrl(l.name)} download>Download</a>
				{:else}
					<span class="shrink-0 text-xs text-subtle">No file yet</span>
				{/if}
			</li>
		{/each}
	</ul>

	<h3 class="eyebrow mt-6 mb-2">Archived service runs</h3>
	{#if data.logsError}
		<Notice kind="error">{data.logsError}</Notice>
	{:else if archived.length === 0}
		<p class="text-sm text-muted">No archived Convert Library or EPUB Fixer runs yet.</p>
	{:else}
		<ul class="max-h-80 overflow-y-auto rounded-md border border-line">
			{#each archived as l (l.name)}
				<li class="flex items-center justify-between gap-3 border-b border-line/60 px-3 py-2 last:border-b-0">
					<div class="min-w-0">
						<p class="truncate font-mono text-xs">{l.name}</p>
						<p class="text-xs text-muted">{when(l.modified)} · {size(l.size_bytes)}</p>
					</div>
					<a class="btn-ghost shrink-0" href={maintenance.logUrl(l.name)} download>Download</a>
				</li>
			{/each}
		</ul>
	{/if}
</Section>

<Section title="Recovery" description="Last resort. Only when metadata.db is damaged beyond what a reconnect fixes">
	<div class="rounded-md border border-danger/50 bg-surface-2 p-4">
		<h3 class="font-medium text-danger">Restore Calibre database</h3>
		<div class="mt-2 space-y-2 text-sm text-muted">
			<p>
				Rebuilds metadata.db from the metadata.opf file next to each book,
				then <strong class="text-fg">wipes every book-linked record in app.db</strong>: shelves' contents, read status,
				bookmarks, hidden books, Kobo sync state, download history, Hardcover matches.
			</p>
			<p>Both databases are copied to /config/backup first. Ingest and cover services pause while it runs; it can take many minutes.</p>
		</div>
		<label class="mt-4 block text-sm" data-search="skip">
			<span class="mb-1 block">Type <strong class="font-mono text-fg">RESTORE</strong> to enable the button</span>
			<input class="input w-full max-w-xs font-mono" bind:value={restoreWord} autocomplete="off" spellcheck="false" disabled={restore.busy} />
		</label>
		<button
			class="btn-outline mt-3 border-danger text-danger"
			disabled={!restoreArmed || restore.busy}
			aria-busy={restore.busy}
			onclick={() => (restoreConfirmOpen = true)}
		>
			{restore.busy ? 'Restoring… keep this page open' : 'Restore database'}
		</button>
		{#if restore.error}<p role="alert" class="mt-3 text-sm text-danger">{restore.error}</p>{/if}
		{#if restoreResult}<p role="status" class="mt-3 text-sm text-success">{restoreResult}</p>{/if}
	</div>
</Section>

<ConfirmDialog
	bind:open={confirmOpen}
	title={asking?.label ?? ''}
	confirmLabel={asking?.label ?? 'Confirm'}
	onconfirm={() => asking && run(asking)}
>
	{asking?.confirm}
</ConfirmDialog>

<ConfirmDialog bind:open={restoreConfirmOpen} title="Restore the Calibre database?" confirmLabel="Restore now" danger onconfirm={runRestore}>
	This cannot be undone from here: all shelves, read status and sync data tied to books are deleted. Backups go to
	/config/backup.
</ConfirmDialog>
