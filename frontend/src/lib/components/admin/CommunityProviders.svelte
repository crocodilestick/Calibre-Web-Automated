<script lang="ts">
	// Settings > Metadata > Community providers: one-file metadata providers kept in the
	// community repository, installed here instead of shipping with CWA.
	import { onMount } from 'svelte';
	import { communityProviders, type CommunityProvider, type CommunityProviders } from '$lib/api/admin';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { PROVIDERS_REPO } from '$lib/links';
	import Section from '$lib/components/admin/Section.svelte';
	import { Task } from '$lib/task.svelte';

	let { onchange }: { onchange?: () => void } = $props();

	const TRUST_KEY = 'cwa-community-providers-ok';

	let data = $state<CommunityProviders | null>(null);
	let query = $state('');
	let busyId = $state<string | null>(null);
	let pending = $state<CommunityProvider | null>(null);
	let asking = $state(false);
	const load = new Task();
	const act = new Task();

	const rows = $derived.by(() => {
		const q = query.trim().toLowerCase();
		const all = data?.providers ?? [];
		if (!q) return all;
		return all.filter((p) =>
			[p.name, p.id, p.description, p.author, ...p.languages, ...p.regions].join(' ').toLowerCase().includes(q)
		);
	});
	const installedCount = $derived((data?.providers ?? []).filter((p) => p.installed).length);

	async function refresh(force = false) {
		const r = await load.run(() => communityProviders.get(force));
		if (r) data = r;
	}
	onMount(() => refresh());

	async function run(p: CommunityProvider, what: 'install' | 'remove') {
		busyId = p.id;
		const r = await act.run(
			() => (what === 'install' ? communityProviders.install(p.id) : communityProviders.remove(p.id)),
			what === 'install' ? `${p.name} is installed and added to the bottom of the provider order.` : `${p.name} is removed.`
		);
		busyId = null;
		if (r) {
			data = r;
			onchange?.();
		}
	}

	function install(p: CommunityProvider) {
		let trusted = false;
		try {
			trusted = localStorage.getItem(TRUST_KEY) === '1';
		} catch {
			/* private mode */
		}
		if (trusted) run(p, 'install');
		else {
			pending = p;
			asking = true;
		}
	}

	function confirmTrust() {
		try {
			localStorage.setItem(TRUST_KEY, '1');
		} catch {
			/* private mode */
		}
		const p = pending;
		pending = null;
		if (p) run(p, 'install');
	}

	const blocked = (p: CommunityProvider) => p.broken || !!p.retired || !!p.incompatible;
	const tags = (p: CommunityProvider) => [...p.regions, ...p.languages.map((l) => l.toLowerCase())];
</script>

<Section
	title="Community providers"
	description="Extra metadata sources made by other CWA users, mostly for one country or language. Install only the ones you need."
>
	{#snippet actions()}
		<button class="btn-outline" disabled={load.busy} onclick={() => refresh(true)}>
			{load.busy ? 'Checking…' : 'Check for updates'}
		</button>
	{/snippet}

	{#if act.error}<Notice kind="error">{act.error}</Notice>{/if}
	{#if act.done}<Notice kind="success">{act.done}</Notice>{/if}
	{#if load.error}<Notice kind="error">{load.error}</Notice>{/if}
	{#if data?.error}<Notice kind="error">{data.error}</Notice>{/if}

	{#if !data && load.busy}
		<p class="text-sm text-muted">Loading the community list…</p>
	{:else if data}
		{#if data.providers.length > 8}
			<input class="input mb-3 w-full max-w-sm" type="search" placeholder="Filter by name, country or language"
				aria-label="Filter community providers" bind:value={query} />
		{/if}

		{#if !data.providers.length && !data.error}
			<p class="text-sm text-muted">No community providers yet.</p>
		{/if}

		<ul class="divide-y divide-line">
			{#each rows as p (p.id)}
				<li class="flex flex-wrap items-start justify-between gap-3 py-3 {blocked(p) && !p.installed ? 'opacity-60' : ''}">
					<div class="min-w-0 flex-1">
						<p class="text-sm">
							<span class="font-medium">{p.name}</span>
							{#if p.installed}
								<span class="chip ml-1 border-accent text-[0.65rem] text-accent">installed {p.installed_version ?? ''}</span>
							{/if}
							{#if p.update_available}<span class="chip ml-1 text-[0.65rem] text-accent">update {p.version}</span>{/if}
							{#if p.retired}<span class="chip ml-1 border-accent text-[0.65rem] text-accent">now built in</span>
							{:else if p.broken}<span class="chip ml-1 text-[0.65rem] text-danger">broken</span>{/if}
							{#if !p.listed}<span class="chip ml-1 text-[0.65rem] text-subtle">not in the list</span>{/if}
							{#each tags(p) as t (t)}<span class="chip ml-1 text-[0.65rem] text-subtle">{t}</span>{/each}
						</p>
						{#if p.description}<p class="mt-0.5 text-sm break-words text-muted">{p.description}</p>{/if}
						<p class="mt-0.5 text-xs text-subtle">
							{#if p.version && !p.installed}<span>v{p.version}</span>{#if p.author}&nbsp;· {/if}{/if}{#if p.author}<span>by {p.author}</span>{/if}
							{#if p.homepage} · <a class="underline" href={p.homepage} target="_blank" rel="noopener noreferrer">site</a>{/if}
						</p>
						{#if p.retired}<p class="mt-0.5 text-xs text-muted">{p.retired}</p>
						{:else if p.broken && p.broken_reason}<p class="mt-0.5 text-xs text-danger">Broken: {p.broken_reason}</p>{/if}
						{#if p.incompatible}<p class="mt-0.5 text-xs text-subtle">{p.incompatible}</p>{/if}
						{#if !p.listed}<p class="mt-0.5 text-xs text-subtle">Installed by hand or removed from the community list; it gets no updates.</p>{/if}
					</div>
					<div class="flex gap-2">
						{#if p.installed}
							{#if p.update_available && !blocked(p)}
								<button class="btn-primary" disabled={act.busy} onclick={() => run(p, 'install')}>
									{busyId === p.id ? 'Updating…' : 'Update'}
								</button>
							{/if}
							<button class="btn-outline" disabled={act.busy} onclick={() => run(p, 'remove')}>
								{busyId === p.id && !p.update_available ? 'Removing…' : 'Remove'}
							</button>
						{:else}
							<button class="btn-outline" disabled={act.busy || blocked(p)} onclick={() => install(p)}>
								{busyId === p.id ? 'Installing…' : 'Install'}
							</button>
						{/if}
					</div>
				</li>
			{/each}
		</ul>

		{#if installedCount}
			<p class="mt-3 text-xs text-subtle">Installed providers live in <span class="font-mono break-all">{data.folder}</span> and appear in the provider order above.</p>
		{/if}
	{/if}
	<p class="mt-3 text-xs text-subtle">Is a source missing? <a class="text-accent hover:underline" href={PROVIDERS_REPO} target="_blank" rel="noopener noreferrer">Write a provider</a> and share it with everyone.</p>
</Section>

<ConfirmDialog bind:open={asking} title="Install a community provider?"
	confirmLabel="Install" onconfirm={confirmTrust}>
	<p class="text-sm">
		Community providers are written by other CWA users and reviewed before they're listed. Like Calibre plugins, they
		run inside CWA with the same access as CWA itself, so install only the ones you need.
	</p>
	<p class="mt-2 text-sm text-muted">Each file is checked against the community list before it's installed. You won't be asked again on this browser.</p>
</ConfirmDialog>
