<script lang="ts">
	// The list behind "Get new plugins" in calibre's desktop app. Of about 300 plugins only a
	// few act on files, so those show first. The other groups say why their plugins do nothing
	// here, and searching covers all of them. Fetched only when an admin opens it.
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { calibrePlugins, type CataloguePlugin, type PluginCatalogue } from '$lib/api/admin';
	import Icon from '$lib/components/Icon.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { Task } from '$lib/task.svelte';

	let { installed, busy, busyName, oninstall, onclose }: {
		installed: string[];
		busy: boolean;
		busyName: string | null;
		oninstall: (p: CataloguePlugin) => void;
		onclose: () => void;
	} = $props();

	const STEP = 30;
	type Group = CataloguePlugin['group'];
	const GROUPS: { id: Group; label: string; why: string }[] = [
		{ id: 'works', label: 'Work in CWA', why: 'These work on book files or give CWA something new, and don’t need Calibre’s window.' },
		{
			id: 'desktop',
			label: 'Need Calibre’s desktop app',
			why: 'These add buttons, tools or shops to Calibre’s own window. CWA runs Calibre on a server, where that window never opens.'
		},
		{ id: 'covered', label: 'CWA does this itself', why: 'CWA has its own way to find, read and write book details, so these are never asked.' },
		{ id: 'other', label: 'Other reasons', why: 'Each of these has its own reason, shown with it.' }
	];

	let data = $state<PluginCatalogue | null>(null);
	let query = $state('');
	let group = $state<Group>('works');
	let most = $state(STEP);
	const load = new Task();

	const searching = $derived(!!query.trim());
	const counts = $derived(Object.fromEntries(GROUPS.map((g) => [g.id, (data?.plugins ?? []).filter((p) => p.group === g.id).length])));
	const shown = $derived(GROUPS.find((g) => g.id === group)!);
	const found = $derived.by(() => {
		const all = data?.plugins ?? [];
		const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
		if (!words.length) return all.filter((p) => p.group === group);
		const hits = all.filter((p) => {
			const text = [p.title, p.name, p.description, p.author].join(' ').toLowerCase();
			return words.every((w) => text.includes(w));
		});
		return [...hits.filter((p) => p.works), ...hits.filter((p) => !p.works)];
	});

	async function refresh(force = false) {
		const r = await load.run(() => calibrePlugins.catalogue(force));
		if (r) data = r;
	}
	onMount(() => refresh());

	const size = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);
	const about = (p: CataloguePlugin) =>
		[p.author && `by ${p.author.replace(/\s*<[^>]*>/g, '')}`, p.updated && `updated ${p.updated}`, p.size && size(p.size)].filter(Boolean).join(' · ');
</script>

<section aria-label="Browse Calibre plugins">
	{#if load.error}<Notice kind="error">{load.error}</Notice>{/if}
	{#if data?.error}
		<Notice kind="info">{data.error}. This is the list from {new Date(data.fetched * 1000).toLocaleDateString()}.</Notice>
	{/if}

	{#if !data && load.busy}
		<p class="text-sm text-muted">Getting Calibre's plugin list…</p>
	{:else if data}
		<div class="flex flex-wrap items-center gap-2">
			<input class="input w-auto min-w-0 flex-1 basis-60" type="search" placeholder="Search all {data.plugins.length} Calibre plugins"
				aria-label="Search Calibre plugins" bind:value={query} oninput={() => (most = STEP)} />
			<button class="btn-ghost text-xs" disabled={load.busy} onclick={() => refresh(true)}>{load.busy ? 'Loading…' : 'Reload list'}</button>
			<button class="btn-ghost text-xs" onclick={onclose}>Close</button>
		</div>

		{#if searching}
			<p class="mt-4 text-sm text-muted" role="status">{found.length} of {data.plugins.length} plugins match.</p>
		{:else}
			<div class="mt-3 flex flex-wrap gap-2" role="group" aria-label="Which plugins to show">
				{#each GROUPS as g (g.id)}
					<button class="inline-flex min-h-9 items-center gap-2 rounded-full border px-3 text-xs transition-colors {group === g.id
						? 'border-accent bg-accent-soft text-fg' : 'border-line text-muted hover:text-fg'}"
						aria-pressed={group === g.id} onclick={() => { group = g.id; most = STEP; }}>
						{g.label} <span class="tabular-nums {group === g.id ? 'text-accent' : 'text-subtle'}">{counts[g.id]}</span>
					</button>
				{/each}
			</div>
			<p class="mt-3 text-sm text-muted">
				{shown.why}
				{#if group === 'covered'}Pick your sources under <a class="text-accent underline underline-offset-4" href="{base}/admin/metadata">Settings › Metadata</a>.{/if}
			</p>
		{/if}

		<ul class="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
			{#each found.slice(0, most) as p (p.title)}
				{@const has = installed.includes(p.name)}
				<li class="flex flex-col rounded-card border border-line p-4 {p.works ? 'bg-surface-2' : ''}">
					<div class="flex flex-wrap items-baseline gap-x-2 gap-y-1">
						<h3 class="min-w-0 font-medium break-words">{p.title}</h3>
						<span class="text-xs text-subtle">{p.version}</span>
						{#if has}<span class="ml-auto inline-flex items-center gap-1 text-xs text-accent"><Icon name="check" size={14} />installed</span>
						{:else if searching && !p.works}<span class="ml-auto text-xs text-subtle">not for CWA</span>{/if}
					</div>
					{#if p.why_not}<p class="mt-1 text-sm text-fg">{p.why_not}.</p>{/if}
					{#if p.description}<p class="mt-1 line-clamp-3 text-sm break-words text-muted">{p.description}</p>{/if}
					{#if p.note}<p class="mt-1 text-sm text-fg">{p.note.replace(/\.$/, '')}.</p>{/if}
					<div class="mt-auto flex items-end justify-between gap-3 pt-3">
						<p class="min-w-0 text-xs text-subtle">
							{about(p)}{#if p.link}{' · '}<a class="underline" href={p.link} target="_blank" rel="noopener noreferrer" aria-label="Forum thread of {p.title}">forum thread</a>{/if}
						</p>
						{#if p.works && !has}
							<button class="btn-brass shrink-0" disabled={busy} aria-label="Install {p.title}" onclick={() => oninstall(p)}>
								{busyName === p.name ? 'Installing…' : 'Install'}
							</button>
						{/if}
					</div>
				</li>
			{:else}
				<li class="text-sm text-muted md:col-span-2">No plugin matches.</li>
			{/each}
		</ul>
		{#if found.length > most}
			<div class="mt-4 text-center">
				<button class="btn-outline" onclick={() => (most += STEP)}>Show {Math.min(STEP, found.length - most)} more of {found.length - most}</button>
			</div>
		{/if}
	{/if}
</section>
