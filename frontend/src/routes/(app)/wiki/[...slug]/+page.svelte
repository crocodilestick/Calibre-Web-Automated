<script lang="ts">
	import { base } from '$app/paths';
	import WikiArticle from '$lib/components/wiki/WikiArticle.svelte';
	import { wikiSite } from '$lib/state/wiki.svelte';

	let { data } = $props();
	const parts = $derived(data.page.sections.filter((s) => s.level === 2));
</script>

<svelte:head><title>{data.page.title} · Wiki</title></svelte:head>

<div class="max-w-3xl 2xl:grid 2xl:max-w-none 2xl:grid-cols-[minmax(0,48rem)_13rem] 2xl:gap-12">
	<div class="min-w-0">
		<nav class="flex flex-wrap items-center gap-2 text-sm text-muted" aria-label="Where this page is">
			<a class="hover:text-accent" href="{base}/wiki">The wiki</a><span aria-hidden="true">›</span><span>{data.page.group}</span>
		</nav>
		<h1 class="mt-3 font-serif text-4xl leading-tight sm:text-5xl">{data.page.title}</h1>
		{#if data.page.description}<p class="mt-2 mb-8 text-muted">{data.page.description}</p>{/if}
		{#key data.page.slug}<WikiArticle page={data.page} />{/key}

		<nav class="mt-12 grid grid-cols-1 gap-3 border-t border-line pt-6 sm:grid-cols-2" aria-label="More pages">
			{#if data.before}<a class="rounded-card border border-line p-4 hover:border-accent" href="{base}/wiki/{data.before.slug}"><span class="eyebrow block">Previous</span><span class="font-serif text-lg">{data.before.title}</span></a>{:else}<span></span>{/if}
			{#if data.after}<a class="rounded-card border border-line p-4 text-right hover:border-accent" href="{base}/wiki/{data.after.slug}"><span class="eyebrow block">Next</span><span class="font-serif text-lg">{data.after.title}</span></a>{/if}
		</nav>
		<p class="mt-6 text-xs text-subtle">
			From the wiki of the version you run.
			<a class="text-accent hover:underline" href={wikiSite({ slug: data.page.slug, id: '' })} target="_blank" rel="noopener noreferrer">Newest version on the website</a>
		</p>
	</div>
	{#if parts.length > 1}
		<nav class="thin-scroll sticky top-20 hidden max-h-[calc(100dvh-6rem)] self-start overflow-y-auto 2xl:block" aria-label="On this page">
			<p class="eyebrow mb-2">On this page</p>
			<ul class="border-l border-line text-sm">
				{#each parts as s (s.id)}<li><a class="block py-1 pl-3 text-muted hover:text-accent" href="#{s.id}">{s.title}</a></li>{/each}
			</ul>
		</nav>
	{/if}
</div>
