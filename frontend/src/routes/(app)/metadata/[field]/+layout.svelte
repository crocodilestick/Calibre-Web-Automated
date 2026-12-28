<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { MANAGED_FIELDS } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import { FIELD_INFO } from '$lib/components/metadata/fields';
	import { notice, undo } from '$lib/components/metadata/notice.svelte';

	let { data, children } = $props();
	const field = $derived(data.field);
	const info = $derived(FIELD_INFO[field]);

	const view = $derived(page.url.pathname.replace(/\/$/, '').split(`/metadata/${field}`)[1]?.slice(1) ?? '');
	const views = $derived([
		{ id: '', label: info.label, count: data.list.values.length },
		{ id: 'rules', label: 'Rules', count: data.list.rules },
		{ id: 'history', label: 'History', count: 0 }
	]);

	// On a phone the tabs are wider than the page: bring the open one into view.
	let tabs = $state<HTMLElement>();
	$effect(() => {
		void field;
		const tab = tabs?.querySelector<HTMLElement>('[aria-current]');
		if (!tabs || !tab) return;
		const [box, open] = [tabs.getBoundingClientRect(), tab.getBoundingClientRect()];
		if (open.left < box.left || open.right > box.right) tabs.scrollLeft += open.left - box.left - (box.width - open.width) / 2;
	});

	// Another field starts clean.
	$effect(() => {
		void field;
		return () => (notice.now = null);
	});
</script>

<svelte:head><title>Metadata manager · CWA</title></svelte:head>

<PageHeader heading="Metadata *manager*" subtitle="Rename, merge and delete values across every book in the library.">
	{#snippet actions()}<a class="btn-outline text-sm" href="{base}/metadata/fetches">Metadata fetches</a>{/snippet}
</PageHeader>

<!-- One spine-tab per field, standing on a plank. -->
<nav bind:this={tabs} aria-label="Field" class="mb-0 flex gap-1.5 overflow-x-auto px-1">
	{#each MANAGED_FIELDS as f (f)}
		{@const fi = FIELD_INFO[f]}
		{@const current = f === field}
		<a
			href="{base}/metadata/{f}{view ? `/${view}` : ''}"
			aria-current={current ? 'page' : undefined}
			data-sveltekit-noscroll
			class="flex shrink-0 items-center gap-2 rounded-t-md border border-b-0 px-4 pt-2.5 pb-2 text-sm transition-colors {current
				? 'border-accent/60 bg-accent text-accent-fg font-bold'
				: 'border-line bg-surface-2 text-muted hover:text-accent'}"
		>
			<Icon name={fi.icon} size={15} />{fi.label}
		</a>
	{/each}
</nav>
<div class="plank mb-4" aria-hidden="true"></div>

<nav aria-label="View" class="mb-6 flex overflow-x-auto border-b border-line">
	{#each views as v (v.id)}
		<a
			href="{base}/metadata/{field}{v.id ? `/${v.id}` : ''}"
			aria-current={view === v.id ? 'page' : undefined}
			data-sveltekit-noscroll
			class="flex min-h-11 shrink-0 items-baseline border-b-2 px-3 pt-2 font-serif text-xl transition-colors sm:px-4 {view === v.id
				? 'border-accent text-fg'
				: 'border-transparent text-muted hover:text-fg'}"
			>{v.label}{#if v.count}<span class="ml-1.5 font-sans text-xs text-subtle tabular-nums">{v.count.toLocaleString()}</span>{/if}</a
		>
	{/each}
</nav>

{@render children()}

{#if notice.now}
	{@const n = notice.now}
	<div
		class="sticky bottom-4 z-30 mt-6 flex items-center gap-3 rounded-card border bg-surface/95 px-4 py-2.5 text-sm shadow-card backdrop-blur-sm {n.tone === 'ok' ? 'border-accent/50' : 'border-danger/50 text-danger'}"
		role="status"
	>
		<Icon name={n.tone === 'ok' ? 'circle_check' : 'alert'} size={17} class="shrink-0 {n.tone === 'ok' ? 'text-accent' : ''}" />
		<span class="line-clamp-4 min-w-0 flex-1 [overflow-wrap:anywhere]">{n.text}</span>
		{#if n.undo}
			{@const u = n.undo}
			<button class="btn-outline min-h-9 shrink-0 py-1" disabled={notice.undoing} onclick={() => undo(u.field, u.change)}>{notice.undoing ? 'Undoing…' : 'Undo'}</button>
		{/if}
		<button class="-mr-1 grid size-9 shrink-0 place-items-center rounded-md hover:bg-surface-2" aria-label="Dismiss" onclick={() => (notice.now = null)}><Icon name="x" size={14} /></button>
	</div>
{/if}
