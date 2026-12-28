<script lang="ts">
	import type { Snippet } from 'svelte';
	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { __t } from '$lib/i18n';
	import { findTarget } from '$lib/search/reveal';

	let {
		title,
		id,
		description = '',
		folded = false,
		actions,
		children
	}: {
		title: string;
		/** Names the section as a landmark, and is its address (#id). */
		id?: string;
		description?: string;
		/** Starts closed, showing the title only. A link or a search result that points here opens it. */
		folded?: boolean;
		actions?: Snippet;
		children: Snippet;
	} = $props();

	const wanted = $derived.by(() => {
		const found = findTarget(page.url.hash);
		return page.url.hash === `#${id}` || (found !== null && [found, __t(found)].includes(title));
	});
	let open = $state(false);
	$effect(() => {
		if (wanted) open = true;
	});
</script>

{#snippet heading()}
	<div class="min-w-0">
		<div class="flex items-center">
			<h2 id={id && `${id}-title`} class="min-w-0 font-serif text-xl tracking-tight">{title}</h2><WikiHelp label={title} />
		</div>
		{#if description}<p class="mt-1 text-sm text-muted">{description}</p>{/if}
	</div>
{/snippet}

<section {id} aria-labelledby={id && `${id}-title`} class="mb-6 rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
	{#if folded}
		<details bind:open>
			<summary class="flex cursor-pointer list-none items-center justify-between gap-3 [&::-webkit-details-marker]:hidden">
				{@render heading()}
				<Icon name="chevron_down" size={18} class="shrink-0 text-muted transition-transform {open ? 'rotate-180' : ''}" />
			</summary>
			<div class="mt-4 border-t border-line pt-4">{@render children()}</div>
		</details>
	{:else}
		<header class="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-line pb-3">
			{@render heading()}
			{#if actions}<div class="flex flex-wrap items-center gap-2">{@render actions()}</div>{/if}
		</header>
		{@render children()}
	{/if}
</section>
