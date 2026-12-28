<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		title = '',
		heading = '',
		subtitle = '',
		actions,
		tools
	}: {
		title?: string;
		/** The title with its brass italic part between asterisks: "Most *borrowed*". One text, so a
		    translation can put the accent where its own word order wants it. */
		heading?: string;
		subtitle?: string;
		actions?: Snippet;
		/** A second row under the actions, shown from lg up (the book list's select/view switches). */
		tools?: Snippet;
	} = $props();

	const split = $derived(heading.match(/^([^*]*)\*(.*)\*([^*]*)$/s));
</script>

<!-- From lg up the hero gets more air above (the search bar is close) and the list's own
     switches move up beside it via `tools`, so the gap to the first shelf matches the gap above. -->
<header class="mb-8 flex lg:mt-4 lg:mb-10 flex-wrap items-end justify-between gap-x-6 gap-y-4">
	<div class="min-w-0">
		<h1 class="[overflow-wrap:anywhere] font-serif text-5xl leading-[0.95] tracking-[-0.01em] sm:text-6xl lg:text-7xl">
			{#if split}{split[1]}<span class="text-accent italic">{split[2]}</span>{split[3]}{:else}{title || heading}{/if}
		</h1>
		{#if subtitle}<p class="mt-3 text-sm text-subtle">{subtitle}</p>{/if}
	</div>
	{#if actions || tools}
		<div class="{actions ? 'flex' : 'hidden lg:flex'} flex-col items-start gap-3 lg:ml-auto lg:items-end">
			{#if actions}<div class="flex flex-wrap items-center gap-2 lg:justify-end">{@render actions()}</div>{/if}
			{#if tools}<div class="hidden lg:block">{@render tools()}</div>{/if}
		</div>
	{/if}
</header>
