<script lang="ts">
	import { copyText } from '$lib/clipboard';
	import { auth, type KoboTokenInfo, type UserProfile } from '$api';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import { Task } from '$lib/task.svelte';
	import KoboSyncGuide from '$lib/components/shelves/KoboSyncGuide.svelte';

	let guideOpen = $state(false);

	// Kobo sync for the signed-in user: the device's api_endpoint URL (a secret that logs the
	// device in as this user), deleting it, forcing a full re-sync and shelf-only sync.
	let { profile, onupdated }: { profile: UserProfile; onupdated: (p: UserProfile) => void } = $props();

	let exists = $state(false);
	$effect.pre(() => {
		exists = profile.profile.kobo_token_exists;
	});
	let info = $state<KoboTokenInfo | null>(null);
	let ask = $state<'delete' | 'sync' | null>(null);
	let copied = $state(false);

	const tokenTask = new Task();
	const syncTask = new Task();
	const shelvesTask = new Task();

	async function show() {
		const res = await tokenTask.run(() => auth.createKoboToken());
		if (res) {
			info = res;
			exists = true;
		}
	}
	async function remove() {
		const res = await tokenTask.run(() => auth.deleteKoboToken(), 'Kobo token deleted. Devices using it can no longer sync.');
		if (res) {
			info = null;
			exists = false;
		}
	}
	async function fullSync() {
		const res = await syncTask.run(() => auth.koboFullSync());
		if (res) syncTask.done = `Sync history cleared (${res.deleted} ${res.deleted === 1 ? 'entry' : 'entries'}). The next sync sends every book again.`;
	}
	const publicTask = new Task();
	let publicShelves = $state(false);
	$effect.pre(() => {
		publicShelves = profile.profile.kobo_sync_public_shelves;
	});
	async function setPublicShelves(value: boolean) {
		const updated = await publicTask.run(() => auth.updateProfile({ kobo_sync_public_shelves: value }), 'Saved.');
		if (updated) onupdated(updated);
		else publicShelves = profile.profile.kobo_sync_public_shelves;
	}
	// Removing a public-shelf book on the device archives it; without the Archived view
	// the reader could never get it back, so it is left alone and returns when edited.
	const archivedHidden = $derived(profile.profile.sidebar?.archived === false);
	let shelvesOnly = $state(false);
	$effect.pre(() => {
		shelvesOnly = profile.profile.kobo_only_shelves_sync;
	});
	async function setShelvesOnly(value: boolean) {
		const updated = await shelvesTask.run(() => auth.updateProfile({ kobo_only_shelves_sync: value }), 'Saved.');
		if (updated) onupdated(updated);
		else shelvesOnly = profile.profile.kobo_only_shelves_sync;
	}
	async function copy(text: string) {
		try {
			await copyText(text);
			copied = true;
			setTimeout(() => (copied = false), 2000);
		} catch {
			tokenTask.error = 'Could not copy. Select the text and copy it by hand.';
		}
	}
	const endpointLine = $derived(info?.api_endpoint ? `api_endpoint=${info.api_endpoint}` : '');
</script>

<Section title="Kobo" description="Sync your library straight to a Kobo e-reader">
	{#snippet actions()}
		<button type="button" class="btn-ghost text-sm" onclick={() => (guideOpen = true)}>How Kobo sync works</button>
	{/snippet}
	{#if !profile.profile.kobo_sync_enabled}
		<Notice>Kobo sync is switched off on this server. An administrator can enable it in the server settings.</Notice>
	{:else}
		{#if tokenTask.error}<Notice kind="error">{tokenTask.error}</Notice>{/if}
		{#if tokenTask.done}<Notice kind="success">{tokenTask.done}</Notice>{/if}

		{#if info}
			<div class="mb-4 rounded-md border border-line bg-surface-2 p-4">
				{#if info.api_endpoint && !info.warning}
					<p class="text-sm text-muted">Open <code>.kobo/Kobo/Kobo eReader.conf</code> on the device and set this line:</p>
					<code class="mt-2 block rounded bg-surface-3 px-3 py-2 text-sm break-all select-all">{endpointLine}</code>
					<div class="mt-3 flex flex-wrap gap-2">
						<button class="btn-outline" onclick={() => copy(endpointLine)}>{copied ? 'Copied' : 'Copy line'}</button>
						<button class="btn-ghost" onclick={() => (info = null)}>Hide</button>
					</div>
				{:else}
					<p class="text-sm text-accent">{info.warning ?? 'The Kobo endpoint URL could not be built on this server.'}</p>
					<p class="mt-2 text-sm text-muted">Kobo token:</p>
					<code class="mt-1 block rounded bg-surface-3 px-3 py-2 text-sm break-all select-all">{info.token}</code>
					<div class="mt-3 flex flex-wrap gap-2">
						<button class="btn-outline" onclick={() => copy(info!.token)}>{copied ? 'Copied' : 'Copy token'}</button>
						<button class="btn-ghost" onclick={() => (info = null)}>Hide</button>
					</div>
				{/if}
				<p class="mt-3 text-xs text-subtle">Keep this private: anyone with it can sync as you.</p>
			</div>
		{/if}

		<div class="flex flex-wrap gap-2">
			{#if !info}
				<button class="btn-primary" disabled={tokenTask.busy} onclick={show}>
					{tokenTask.busy ? 'Working…' : exists ? 'Show Kobo setup URL' : 'Create Kobo setup URL'}
				</button>
			{/if}
			{#if exists}
				<button class="btn-outline border-danger text-danger" disabled={tokenTask.busy} onclick={() => (ask = 'delete')}>Delete token</button>
				<button class="btn-outline" disabled={syncTask.busy} onclick={() => (ask = 'sync')}>
					{syncTask.busy ? 'Clearing…' : 'Force full Kobo sync'}
				</button>
			{:else}
				<span class="self-center text-sm text-subtle">No device set up yet.</span>
			{/if}
		</div>
		{#if syncTask.error}<div class="mt-3"><Notice kind="error">{syncTask.error}</Notice></div>{/if}
		{#if syncTask.done}<div class="mt-3"><Notice kind="success">{syncTask.done}</Notice></div>{/if}

		<div class="mt-4 border-t border-line pt-2">
			<Toggle
				bind:checked={() => shelvesOnly, (v) => { shelvesOnly = v; setShelvesOnly(v); }}
				disabled={shelvesTask.busy}
				label="Sync only books in selected shelves"
				hint="Turning this on removes books on other shelves from the device at the next sync."
			/>
			{#if shelvesTask.error}<Notice kind="error">{shelvesTask.error}</Notice>{/if}
			{#if shelvesTask.done}<p role="status" class="text-xs text-success">{shelvesTask.done}</p>{/if}
			<Toggle
				bind:checked={() => publicShelves, (v) => { publicShelves = v; setPublicShelves(v); }}
				disabled={publicTask.busy}
				label="Also sync public shelves"
				hint="Adds other people's public shelves whose owner turned on Sync with Kobo. Their owner decides what is on them."
			/>
			{#if publicShelves && shelvesOnly && archivedHidden}
				<p class="text-xs text-muted">
					The Hidden books section is off for you, so a public-shelf book you remove on the Kobo comes back the next time it is edited. Turn on Hidden books in your sidebar settings to keep removals.
				</p>
			{/if}
			{#if publicTask.error}<Notice kind="error">{publicTask.error}</Notice>{/if}
			{#if publicTask.done}<p role="status" class="text-xs text-success">{publicTask.done}</p>{/if}
		</div>
	{/if}
</Section>

<ConfirmDialog bind:open={() => ask === 'delete', (v) => !v && ask === 'delete' && (ask = null)} title="Delete the Kobo token?" confirmLabel="Delete" danger onconfirm={remove}>
	Devices set up with the current URL stop syncing. You can create a new URL afterwards.
</ConfirmDialog>
<ConfirmDialog bind:open={() => ask === 'sync', (v) => !v && ask === 'sync' && (ask = null)} title="Force a full Kobo sync?" confirmLabel="Clear sync history" onconfirm={fullSync}>
	This clears the record of what has been synced, so your Kobo receives every book again at its next sync.
</ConfirmDialog>
<KoboSyncGuide bind:open={guideOpen} />
