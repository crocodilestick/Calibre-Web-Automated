<script lang="ts">
	import { tick } from 'svelte';
	import { afterNavigate } from '$app/navigation';
	import { page as here } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import WikiContents from '$lib/components/wiki/WikiContents.svelte';
	import { askSearch } from '$lib/search/ask';
	import { wikiView } from '$lib/state/wiki.svelte';

	let { data, children } = $props();

	let column: HTMLElement | undefined = $state();
	let folded: HTMLDetailsElement | undefined = $state();
	const shelves = $derived(!here.params.slug && wikiView.mode === 'shelves');

	afterNavigate(async () => {
		if (folded) folded.open = false;
		await tick();
		const current = column?.querySelector<HTMLElement>('[aria-current="page"]');
		if (!column || !current) return;
		const at = current.getBoundingClientRect().top - column.getBoundingClientRect().top;
		if (at < 0 || at > column.clientHeight - 80) column.scrollTop += at - column.clientHeight / 3;
	});
</script>

{#if shelves}
	{@render children()}
{:else}
	<div class="mx-auto max-w-[84rem] xl:grid xl:grid-cols-[15rem_minmax(0,1fr)] xl:gap-12">
		<nav bind:this={column} class="thin-scroll sticky top-20 hidden max-h-[calc(100dvh-6rem)] self-start overflow-y-auto border-r border-line pr-4 xl:block" aria-label="Wiki contents">
			<div class="mb-4">{@render search(true)}</div>
			<WikiContents pages={data.pages} />
		</nav>
		<div class="min-w-0">
			<div class="mb-6 flex items-start gap-2 xl:hidden">
				<!-- The overview is a list of contents already. -->
				{#if here.params.slug}
					<details bind:this={folded} class="min-w-0 flex-1 rounded-card border border-line bg-surface">
						<summary class="flex min-h-11 cursor-pointer items-center gap-2 px-4 text-sm font-bold"><Icon name="book_open" size={16} />Contents</summary>
						<nav class="border-t border-line p-2" aria-label="Wiki contents"><WikiContents pages={data.pages} /></nav>
					</details>
				{/if}
				{@render search(!here.params.slug)}
			</div>
			{@render children()}
		</div>
	</div>
{/if}

{#snippet search(wide: boolean)}
	<button type="button" class="flex min-h-11 items-center gap-2 rounded-full border border-line px-4 text-sm text-muted hover:border-accent hover:text-fg {wide ? 'w-full' : 'shrink-0'}" aria-label="Search the wiki" onclick={() => askSearch('/wiki ')}>
		<Icon name="search" size={16} /><span class={wide ? '' : 'max-sm:hidden'}>Search the wiki…</span>
	</button>
{/snippet}
