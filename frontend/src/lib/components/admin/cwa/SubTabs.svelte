<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';

	// The views of one settings tab, such as Duplicates' review list and its settings. `also` is a page opened from a view.
	let { tabs }: { tabs: { href: string; label: string; also?: string }[] } = $props();
</script>

<nav class="mb-6 flex flex-wrap gap-x-1 border-b border-line" aria-label="Views">
	{#each tabs as t (t.href)}
		{@const on = [t.href, t.also].includes(page.url.pathname.slice(base.length))}
		<a href="{base}{t.href}" aria-current={on ? 'page' : undefined}
			class="-mb-px border-b-2 px-2 py-2 sm:px-3 text-sm {on ? 'border-accent text-fg' : 'border-transparent text-muted hover:text-fg'}">{t.label}</a>
	{/each}
</nav>
