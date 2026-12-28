<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { session } from '$lib/state/session.svelte';

	// Between asking for a book now and waiting for one that isn't out yet.
	const tabs = [
		{ href: `${base}/search/sources`, label: 'Request a book' },
		{ href: `${base}/upcoming`, label: 'Upcoming' }
	];
	const shown = $derived(!!session.user?.features?.book_requests && !!session.user?.features?.upcoming);
</script>

{#if shown}
	<nav class="mb-6 flex gap-1 border-b border-line" aria-label="Requests">
		{#each tabs as t (t.href)}
			{@const on = page.url.pathname === t.href}
			<a href={t.href} aria-current={on ? 'page' : undefined}
				class="-mb-px border-b-2 px-3 py-2 text-sm {on ? 'border-accent text-fg' : 'border-transparent text-muted hover:text-fg'}">{t.label}</a>
		{/each}
	</nav>
{/if}
