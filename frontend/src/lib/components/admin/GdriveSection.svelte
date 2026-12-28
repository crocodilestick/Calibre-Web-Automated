<script lang="ts">
	import { adminHelpers, type GdriveStatus } from '$lib/api/adminHelpers';
	import { Task } from '$lib/task.svelte';
	import Notice from './Notice.svelte';
	import Section from './Section.svelte';

	// Google Drive: on/off, folder, watch. Authenticating is a page load of /gdrive/authenticate,
	// which redirects to Google and comes back to this page.
	let { status: initial, onchange }: { status: GdriveStatus | null; onchange?: (status: GdriveStatus) => void } = $props();

	let status = $state<GdriveStatus | null>((() => initial)());
	const task = new Task();
	const load = new Task();

	async function refresh() {
		const s = await load.run(() => adminHelpers.gdrive.status());
		if (s) status = s;
	}

	async function watch(on: boolean) {
		const s = await task.run(
			() => (on ? adminHelpers.gdrive.watch() : adminHelpers.gdrive.revoke()),
			on ? 'Watching metadata.db for changes.' : 'Watch revoked.'
		);
		if (s) status = s;
	}

	let folder = $state((() => initial?.folder ?? '')());
	async function update(changes: { enabled?: boolean; folder?: string }, done: string) {
		const s = await task.run(() => adminHelpers.gdrive.update(changes), done);
		if (s) {
			status = s;
			folder = s.folder;
			onchange?.(s);
		}
	}

	const expires = $derived(status?.watch_expiration ? new Date(status.watch_expiration).toLocaleString() : '');
</script>

<Section title="Google Drive" description="Keep the Calibre library on Google Drive">
	{#snippet actions()}
		<button class="btn-ghost" disabled={load.busy} onclick={refresh}>{load.busy ? 'Checking…' : 'Refresh'}</button>
	{/snippet}
	{#if load.error}<Notice kind="error">{load.error}</Notice>{/if}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}

	{#if !status}
		<p class="text-sm text-muted">Google Drive status couldn't be loaded.</p>
	{:else if !status.supported}
		<p class="text-sm text-muted">Google Drive support isn't installed on this server.</p>
	{:else if !status.enabled}
		<p class="mb-3 text-sm text-muted">
			Google Drive is off. Turning it on needs a <code>client_secrets.json</code> for a web application in the config folder.
		</p>
		<button class="btn-primary" disabled={task.busy} onclick={() => update({ enabled: true }, 'Google Drive is on. Authenticate it next.')}>
			{task.busy ? 'Turning on…' : 'Use Google Drive'}
		</button>
	{:else}
		{#if status.error}<Notice kind="error">{status.error}</Notice>{/if}
		<dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
			<dt class="text-subtle">Authentication</dt>
			<dd>{status.authenticated ? 'Authenticated' : 'Not authenticated'}</dd>
			<dt class="text-subtle">Folder</dt>
			<dd class="min-w-0">
				{#if status.authenticated}
					<form class="flex flex-wrap gap-2" onsubmit={(e) => { e.preventDefault(); update({ folder }, 'Folder saved.'); }}>
						<input class="input min-w-0 flex-1" list="gdrive-folders" bind:value={folder} aria-label="Google Drive folder" placeholder="Library folder on the Drive" />
						<datalist id="gdrive-folders">{#each status.folders as f (f)}<option value={f}></option>{/each}</datalist>
						<button class="btn-outline" disabled={task.busy || folder.trim() === status.folder}>Save folder</button>
					</form>
				{:else}
					<span class="break-all">{status.folder || 'Authenticate first'}</span>
				{/if}
			</dd>
			<dt class="text-subtle">Watch metadata.db</dt>
			<dd>{status.watching ? `On${expires ? `, renews by ${expires}` : ''}` : 'Off'}</dd>
		</dl>
		<div class="mt-4 flex flex-wrap gap-2">
			{#if status.authenticate_url}
				<a class="btn-outline" href={status.authenticate_url} data-sveltekit-reload>
					{status.authenticated ? 'Re-authenticate Google Drive' : 'Authenticate Google Drive'}
				</a>
			{/if}
			{#if status.authenticated}
				{#if status.watching}
					<button class="btn-outline" disabled={task.busy} onclick={() => watch(false)}>{task.busy ? 'Revoking…' : 'Revoke watch'}</button>
				{:else}
					<button class="btn-primary" disabled={task.busy} onclick={() => watch(true)}>{task.busy ? 'Subscribing…' : 'Watch metadata.db'}</button>
				{/if}
			{/if}
			<button class="btn-ghost text-danger ml-auto" disabled={task.busy} onclick={() => update({ enabled: false }, 'Google Drive is off.')}>Stop using Google Drive</button>
		</div>
		<p class="mt-2 text-xs text-subtle">Authenticating opens Google's consent screen and brings you back here.</p>
	{/if}
</Section>
