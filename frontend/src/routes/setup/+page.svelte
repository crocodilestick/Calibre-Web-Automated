<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { adminHelpers } from '$lib/api/adminHelpers';
	import { maintenance } from '$lib/api/maintenance';
	import { Task } from '$lib/task.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import GdriveSection from '$lib/components/admin/GdriveSection.svelte';
	import PathPicker from '$lib/components/admin/PathPicker.svelte';
	import AuthShell from '../login/AuthShell.svelte';

	// The first page of a new server: which folder is the library? Also where a server ends up
	// whose library went missing (an unmounted drive), so a new one is never the first offer there.
	let { data } = $props();

	const setup = untrack(() => data.setup);
	const missing = !!setup?.previous;
	let path = $state(setup?.suggested ?? '');
	let create = $state(!missing && !setup?.suggested_has_library && !setup?.google_drive);
	let drive = $state(!!setup?.google_drive);
	let browsing = $state(false);
	const save = new Task();

	// metadata.db is there but doesn't open: the restore on Settings > Maintenance is out of reach.
	const damaged = missing && !!setup?.suggested_has_library && !setup?.google_drive;
	const restore = new Task();
	let restoreWord = $state('');

	/** The server restarts to open the rebuilt library. One good answer can still come from before that. */
	async function waitForLibrary() {
		for (let tries = 0, good = 0; tries < 60 && good < 4; tries++) {
			await new Promise((resolve) => setTimeout(resolve, 2000));
			const now = await adminHelpers.setup.get().catch(() => null);
			good = now?.configured ? good + 1 : 0;
		}
	}

	async function rebuild(event: SubmitEvent) {
		event.preventDefault();
		const done = await restore.run(async () => {
			const result = await maintenance.restoreCalibreDb(restoreWord);
			await waitForLibrary();
			return result;
		});
		if (done) await goto(`${base}/`, { invalidateAll: true, replaceState: true });
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		const done = await save.run(() => adminHelpers.setup.save(path.trim(), create && !drive));
		if (done) await goto(`${base}/`, { invalidateAll: true, replaceState: true });
	}
</script>

<svelte:head><title>Choose a library · CWA</title></svelte:head>

<AuthShell>
	{#snippet heading()}{#if missing}Your library<br />has gone <span class="text-accent italic">missing.</span>{:else}Where do<br />your books <span class="text-accent italic">live?</span>{/if}{/snippet}

	{#if !setup}
		<p class="text-sm text-muted">This server has no library yet. An administrator has to log in and choose one.</p>
		<a class="btn-primary mt-5 min-h-12 w-full text-base" href="{base}/login">Log in as an administrator</a>
	{:else}
		{#if missing}
			<p class="mb-5 flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm" role="alert">
				<Icon name="alert" size={16} class="mt-0.5 shrink-0 text-danger" />
				<span>CWA can't open the library in <code class="break-all">{setup.previous}</code>. If it is on a network or external drive, connect the drive and press “Open this library”.</span>
			</p>
		{/if}
		<form class="flex flex-col gap-5" onsubmit={submit}>
			{#if !drive}
				<fieldset class="flex flex-col gap-3 text-sm">
					<legend class="sr-only">New or existing library</legend>
					<label class="flex items-start gap-3">
						<input type="radio" class="mt-1 accent-accent" bind:group={create} value={false} />
						<span>I have a Calibre library<span class="block text-xs text-subtle">A folder with a metadata.db in it. CWA uses it where it is.</span></span>
					</label>
					<label class="flex items-start gap-3">
						<input type="radio" class="mt-1 accent-accent" bind:group={create} value={true} />
						<span>Start a new, empty library<span class="block text-xs text-subtle">Books you add are stored in this folder.</span></span>
					</label>
				</fieldset>
			{/if}
			<div class="flex flex-col gap-2 text-sm">
				<label for="library-path">Folder on the server</label>
				<div class="flex gap-2">
					<input id="library-path" class="input min-h-12 min-w-0 flex-1 bg-bg font-mono" name="path" autocomplete="off" spellcheck="false" required bind:value={path} />
					<button type="button" class="btn-outline shrink-0" onclick={() => (browsing = true)}>Browse</button>
				</div>
				<p class="text-xs text-subtle">In Docker this is a path inside the container, usually <code>/calibre-library</code>.</p>
			</div>

			{#if save.error}
				<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
					<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{save.error}
				</p>
			{/if}
			<button class="btn-primary min-h-12 text-base" type="submit" disabled={save.busy}>
				{#if save.busy}Opening…{:else if create && !drive}Create the library{:else}Open this library{/if}
			</button>
		</form>
		{#if damaged}
			<details class="mt-6 border-t border-line pt-5 text-sm">
				<summary class="cursor-pointer text-muted">The library is there, but its database is damaged</summary>
				<form class="mt-4 flex flex-col gap-3" onsubmit={rebuild}>
					<p>
						CWA can rebuild metadata.db from the metadata.opf file next to each book. Shelf contents, read status, bookmarks and
						Kobo sync state are reset. Both databases are copied to <code>/config/backup</code> first.
					</p>
					<label class="flex flex-col gap-2">
						<span>Type <code>RESTORE</code> to go on</span>
						<input class="input min-h-12 bg-bg font-mono" bind:value={restoreWord} autocomplete="off" spellcheck="false" disabled={restore.busy} />
					</label>
					{#if restore.error}<p class="text-danger" role="alert">{restore.error}</p>{/if}
					<button class="btn-outline min-h-12" type="submit" disabled={restoreWord !== 'RESTORE' || restore.busy}>
						{restore.busy ? 'Restoring… keep this page open' : 'Restore database'}
					</button>
				</form>
			</details>
		{/if}
		{#if data.gdrive?.supported}
			<details class="mt-6 border-t border-line pt-5 text-sm" open={drive}>
				<summary class="cursor-pointer text-muted">My library is on Google Drive</summary>
				<div class="mt-4"><GdriveSection status={data.gdrive} onchange={(s) => (drive = s.enabled)} /></div>
			</details>
		{/if}
		<PathPicker bind:open={browsing} title="Library folder" start={path} folder onpick={(p) => (path = p)} />
	{/if}
</AuthShell>
