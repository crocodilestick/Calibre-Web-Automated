<script lang="ts">
	import { base } from '$app/paths';
	import { page as here } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import { chapters } from '$lib/wiki/chapters';
	import type { WikiPage } from '$lib/wiki/compile';

	// Every wiki page by chapter, as in any manual. The page being read also lists its own
	// headings, except where the page has room for "On this page" beside the text.
	let { pages }: { pages: WikiPage[] } = $props();
	const slug = $derived(here.params.slug?.replace(/\/$/, ''));
</script>

<ul class="text-sm">
	<li>
		<a href="{base}/wiki" aria-current={slug ? undefined : 'page'} class="entry mb-2 font-bold">Overview</a>
	</li>
	{#each chapters(pages) as c (c.group)}
		<li>
			<details open class="group/chapter mb-2">
				<summary class="flex min-h-9 cursor-pointer list-none items-center justify-between rounded-md px-3 text-xs font-bold tracking-wide text-subtle uppercase hover:text-fg [&::-webkit-details-marker]:hidden">
					{c.group}<Icon name="chevron_down" size={14} class="-rotate-90 transition-transform group-open/chapter:rotate-0" />
				</summary>
				<ul>
					{#each c.pages as p (p.slug)}
						<li>
							<a href="{base}/wiki/{p.slug}" aria-current={p.slug === slug ? 'page' : undefined} class="entry">{p.title}</a>
							{#if p.slug === slug}
								<ul class="mb-2 ml-3 border-l border-line 2xl:hidden">
									{#each p.sections.filter((s) => s.level === 2) as s (s.id)}
										<li><a class="block py-1.5 pl-3 text-muted hover:text-accent" href="#{s.id}">{s.title}</a></li>
									{/each}
								</ul>
							{/if}
						</li>
					{/each}
				</ul>
			</details>
		</li>
	{/each}
</ul>

<style>
	.entry {
		display: block;
		border-radius: 0.375rem;
		padding: 0.4rem 0.75rem;
		color: var(--color-muted);
	}
	.entry:hover {
		color: var(--color-fg);
		background-color: var(--color-surface-2);
	}
	.entry[aria-current='page'] {
		color: var(--color-accent);
		background-color: var(--color-accent-soft);
	}
</style>
