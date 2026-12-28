<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { reviewQueue } from '$lib/state/review.svelte';

	let { children } = $props();

	const root = `${base}/admin/review`;
	const tabs = $derived([
		{ href: `${root}/requests`, label: 'Requests', count: reviewQueue.requests },
		...(reviewQueue.kids !== null || page.url.pathname === `${root}/kids`
			? [{ href: `${root}/kids`, label: 'Kids', count: reviewQueue.kids }]
			: []),
		{ href: root, label: 'New books', count: reviewQueue.held },
		...(reviewQueue.hardcover !== null || page.url.pathname === `${root}/hardcover`
			? [{ href: `${root}/hardcover`, label: 'Hardcover', count: reviewQueue.hardcover }]
			: []),
		{ href: `${root}/duplicates`, label: 'Duplicates', count: reviewQueue.duplicates },
		{ href: `${root}?state=reviewed`, label: 'Reviewed' }
	]);
	const here = $derived(page.url.pathname + (page.url.searchParams.get('state') === 'reviewed' ? '?state=reviewed' : ''));
</script>

<nav class="mb-6 flex flex-wrap gap-1 border-b border-line" aria-label="Views">
	{#each tabs as t (t.href)}
		{@const on = here === t.href}
		<a href={t.href} aria-current={on ? 'page' : undefined}
			class="-mb-px border-b-2 px-2 py-2 sm:px-3 text-sm {on ? 'border-accent text-fg' : 'border-transparent text-muted hover:text-fg'}">{t.label}{#if t.count}<span class="ml-1.5 text-xs tabular-nums text-accent">{t.count}</span>{/if}</a>
	{/each}
</nav>

{@render children()}
