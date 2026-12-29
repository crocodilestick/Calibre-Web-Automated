<script lang="ts">
	import { base } from '$app/paths';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { colorsFor, isUprightSpine } from '$lib/spines';
	import { askSearch } from '$lib/search/ask';
	import { wikiView } from '$lib/state/wiki.svelte';
	import { chapters } from '$lib/wiki/chapters';
	import type { WikiPage } from '$lib/wiki/compile';

	let { data } = $props();

	const all = $derived(chapters(data.pages));
	const VIEWS = [
		{ value: 'list', label: 'List', icon: 'menu' },
		{ value: 'shelves', label: 'Shelves', icon: 'library' }
	] as const;

	// On the shelves, each page is a spine: thicker the more there is to read.
	function look(p: WikiPage) {
		const words = p.sections.reduce((n, s) => n + s.html.replace(/<[^>]+>/g, ' ').split(/\s+/).length, 0);
		const [bg, fg] = colorsFor(p.slug, p.title);
		return `width:${Math.round(38 + Math.min(words / 1200, 1) * 30)}px;height:${Math.round(Math.max(140, Math.min(56 + p.title.length * 7.6, 246)))}px;background-color:${bg};color:${fg}`;
	}
</script>

<svelte:head><title>Wiki · CWA</title></svelte:head>

<PageHeader heading="The *wiki*" subtitle="How everything here works, for the version you run. No internet needed.">
	{#snippet actions()}
		<div class="inline-flex overflow-hidden rounded-full border border-line text-sm" role="group" aria-label="Show the wiki as">
			{#each VIEWS as v (v.value)}
				<button type="button" class="flex h-10 items-center gap-2 px-4 text-muted transition-colors hover:text-fg aria-pressed:bg-surface-3 aria-pressed:text-accent"
					aria-pressed={wikiView.mode === v.value} onclick={() => wikiView.set(v.value)}><Icon name={v.icon} size={15} />{v.label}</button>
			{/each}
		</div>
		{#if wikiView.mode === 'shelves'}
			<button type="button" class="btn-outline" onclick={() => askSearch('/wiki ')}><Icon name="search" size={16} />Search the wiki</button>
		{/if}
		<a class="btn-ghost" href="https://calibre-web-automated.org/docs/" target="_blank" rel="noopener noreferrer">On the website<Icon name="external" size={14} /></a>
	{/snippet}
</PageHeader>

{#if wikiView.mode === 'list'}
	<div class="space-y-10">
		{#each all as c (c.group)}
			<section aria-label={c.group}>
				<h2 class="mb-3 border-b border-line pb-2 font-serif text-2xl">{c.group}</h2>
				<ul class="grid grid-cols-1 gap-x-8 md:grid-cols-2">
					{#each c.pages as p (p.slug)}
						<li>
							<a href="{base}/wiki/{p.slug}" class="group -mx-3 block rounded-md px-3 py-2.5 hover:bg-surface-2">
								<span class="font-bold text-accent group-hover:underline">{p.title}</span>
								{#if p.description}<span class="mt-0.5 block text-sm text-muted">{p.description}</span>{/if}
							</a>
						</li>
					{/each}
				</ul>
			</section>
		{/each}
	</div>
{:else}
	<div class="grid grid-cols-1 gap-x-10 gap-y-12 lg:grid-cols-2">
		{#each all as s (s.group)}
			<section aria-label={s.group} class={s.pages.length > 10 ? 'lg:col-span-2' : ''}>
				<h2 class="eyebrow mb-4">{s.group}</h2>
				<div class="thin-scroll overflow-x-auto overflow-y-hidden pt-3">
					<ul class="flex min-h-[15.4rem] items-end gap-[3px] px-2">
						{#each s.pages as p (p.slug)}
							<li class="shrink-0">
								<a href="{base}/wiki/{p.slug}" title={p.description || p.title} aria-label={p.title} style={look(p)}
									class="volume flex flex-col items-center justify-between rounded-t-[3px] py-3 transition-transform duration-150 hover:-translate-y-2 focus-visible:-translate-y-2">
									<span class="h-0.5 w-[70%] bg-current opacity-50" aria-hidden="true"></span>
									<span class="font-serif text-[1.05rem] leading-none whitespace-nowrap [writing-mode:vertical-rl]" class:rotate-180={!isUprightSpine(p.title)} aria-hidden="true">{p.title}</span>
									<span class="h-0.5 w-[70%] bg-current opacity-50" aria-hidden="true"></span>
								</a>
							</li>
						{/each}
					</ul>
				</div>
				<div class="plank"></div>
			</section>
		{/each}
	</div>
{/if}

<style>
	.volume {
		box-shadow:
			inset -6px 0 0 rgb(0 0 0 / 0.18),
			inset 2px 0 0 rgb(255 255 255 / 0.08),
			0 0 0 1px var(--color-edge);
	}
</style>
