<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { koreader } from '$api';
	import { savedAgo } from '$lib/reader/position';
	import AddDevice from '$lib/components/koreader/AddDevice.svelte';
	import KoreaderSwitch from '$lib/components/admin/KoreaderSwitch.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';

	let { data } = $props();

	// One sync password each; the plugin makes its own when it pairs.
	const passwords = $derived(data.devices?.passwords ?? []);
	/** Apps seen syncing that no listed password was last used by (the account password, the old plugin). */
	const otherDevices = $derived((data.devices?.devices ?? []).filter((d) => !passwords.some((p) => p.last_device === d.device)));
	let renaming = $state<number | null>(null);
	let renameTo = $state('');
	let confirming = $state<number | null>(null);
	let busy = $state(false);
	let error = $state<string | null>(null);

	async function run(action: () => Promise<unknown>) {
		busy = true;
		error = null;
		try {
			await action();
			renaming = confirming = null;
			await invalidate('koreader:setup');
		} catch (e) {
			error = e instanceof Error ? e.message : 'Something went wrong. Try again.';
		} finally {
			busy = false;
		}
	}
	const saveName = (id: number) => run(() => koreader.renamePassword(id, renameTo));
	const revoke = (id: number) => run(() => koreader.revokePassword(id));
</script>

<svelte:head><title>KOReader devices · CWA</title></svelte:head>

<Section id="devices" title="Your devices"
	description="Each device has its own sync password, used instead of your CWA password for reading progress, the OPDS catalog and highlights. Remove one and only that device loses access">
	<div class="flex flex-col gap-4">
		{#if passwords.length}
			<ul class="divide-y divide-line border-b border-line" aria-label="Your devices">
				{#each passwords as p (p.id)}
					<li class="flex flex-wrap items-center gap-x-3 gap-y-2 py-3">
						{#if renaming === p.id}
							<form class="flex min-w-0 flex-1 flex-wrap gap-2" onsubmit={(e) => { e.preventDefault(); saveName(p.id); }}>
								<input class="input w-auto min-w-0 flex-1" aria-label="Device name" maxlength="60" bind:value={renameTo} />
								<button class="btn-primary" disabled={busy || !renameTo.trim()}>Save</button>
								<button type="button" class="btn-outline" onclick={() => (renaming = null)}>Cancel</button>
							</form>
						{:else}
							<div class="min-w-0 flex-1 basis-full sm:basis-0">
								<p class="truncate font-semibold">{p.name}</p>
								<p class="text-subtle text-xs">
									{#if p.last_used}
										{`Last synced ${savedAgo(p.last_used)}${p.last_device ? ` · ${p.last_device}` : ''}`}
									{:else}
										Not used yet
									{/if}
								</p>
							</div>
							{#if confirming === p.id}
								<span class="text-xs">This device stops syncing. Your saved places stay.</span>
								<button class="btn-outline border-danger text-danger" disabled={busy} onclick={() => revoke(p.id)}>Remove</button>
								<button class="btn-outline" disabled={busy} onclick={() => (confirming = null)}>Cancel</button>
							{:else}
								<button class="btn-outline" aria-label="Rename {p.name}" onclick={() => { renaming = p.id; renameTo = p.name; }}>Rename</button>
								<button class="btn-outline border-danger text-danger" aria-label="Remove {p.name}" onclick={() => (confirming = p.id)}>Remove…</button>
							{/if}
						{/if}
					</li>
				{/each}
			</ul>
		{:else}
			<p class="text-sm text-muted">No devices yet. Pairing with the plugin adds one by itself.</p>
		{/if}
		{#if error}<Notice kind="error">{error}</Notice>{/if}
		<AddDevice enabled={data.setup.enabled} more={passwords.length > 0} />
		{#if otherDevices.length}
			<div>
				<p class="mb-1 text-sm">Also syncing</p>
				<ul class="text-muted flex flex-col gap-1 text-sm">
					{#each otherDevices as d (d.device_id ?? d.device)}
						<li>{d.device} · {d.books} {d.books === 1 ? 'book' : 'books'} · last synced {savedAgo(d.last_sync)}</li>
					{/each}
				</ul>
				<p class="text-subtle mt-1 text-xs">These sign in with your CWA password or an older sync password.</p>
			</div>
		{/if}
	</div>
</Section>

{#if data.settings}<KoreaderSwitch settings={data.settings} />{/if}
