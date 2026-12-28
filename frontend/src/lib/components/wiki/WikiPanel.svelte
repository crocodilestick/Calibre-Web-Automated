<script lang="ts">
	import { tick } from 'svelte';
	import { base } from '$app/paths';
	import { afterNavigate } from '$app/navigation';
	import Icon from '$lib/components/Icon.svelte';
	import { wiki, wikiPath, wikiSite } from '$lib/state/wiki.svelte';
	import WikiArticle from './WikiArticle.svelte';

	// The wiki beside the page: a column on wide screens (the page makes room, so a setting and
	// its explanation are both in view), over the page on smaller ones, all of it on a phone.
	let panel: HTMLElement | undefined = $state();
	let body: HTMLElement | undefined = $state();
	const spot = $derived(wiki.spot);
	const page = $derived(spot && wiki.pages?.find((p) => p.slug === spot.slug));
	const small = () => !matchMedia('(min-width: 48rem)').matches;

	let wasOpen = false;
	$effect(() => {
		if (!spot) {
			wasOpen = false;
			return;
		}
		if (!wasOpen) panel?.focus({ preventScroll: true });
		wasOpen = true;
	});

	$effect(() => {
		const id = spot?.id ?? '';
		if (!page || !body) return;
		const box = body;
		tick().then(() => {
			const target = id ? box.querySelector<HTMLElement>(`[data-section="${CSS.escape(id)}"]`) : null;
			box.scrollTop = target ? target.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 16 : 0;
			if (!target) return;
			target.classList.remove('search-reveal');
			void target.offsetWidth;
			target.classList.add('search-reveal');
			setTimeout(() => target.classList.remove('search-reveal'), 2600);
		});
	});

	// Over a phone's page the panel hides where a link led, so it goes; elsewhere it stays open.
	afterNavigate(({ to }) => {
		if (wiki.spot && (small() || to?.route.id?.startsWith('/(app)/wiki'))) wiki.close();
	});

	function onkeydown(event: KeyboardEvent) {
		if (event.key !== 'Escape' || event.defaultPrevented) return;
		event.preventDefault();
		wiki.close();
	}
</script>

{#if spot}
	<!-- svelte-ignore a11y_no_noninteractive_element_interactions, a11y_no_noninteractive_tabindex -->
	<aside
		bind:this={panel}
		tabindex="-1"
		aria-label="Wiki"
		{onkeydown}
		class="wiki-panel fixed inset-y-0 right-0 z-40 flex h-dvh w-full flex-col border-line bg-surface outline-none md:w-[27rem] md:border-l md:shadow-card xl:sticky xl:top-0 xl:z-auto xl:shrink-0 xl:shadow-none"
	>
		<header class="flex h-16 shrink-0 items-center gap-1 border-b border-line px-3">
			{#if wiki.trail.length}
				<button type="button" class="btn-ghost px-2" aria-label="Back" title="Back" onclick={() => wiki.back()}><Icon name="chevron_left" /></button>
			{/if}
			<div class="min-w-0 flex-1 px-2">
				<p class="eyebrow truncate">Wiki{#if page}{' · '}{page.group}{/if}</p>
				<p class="truncate font-serif text-xl leading-tight">{page?.title ?? ''}</p>
			</div>
			<a class="btn-ghost px-2" href="{base}{wikiPath(spot)}" aria-label="Open as a page" title="Open as a page"><Icon name="maximize" size={17} /></a>
			<button type="button" class="btn-ghost px-2" aria-label="Close the wiki" title="Close" onclick={() => wiki.close()}><Icon name="x" /></button>
		</header>
		<div bind:this={body} class="thin-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-5">
			{#if page}
				<WikiArticle {page} onwiki={(to) => wiki.open(to)} onleave={() => small() && wiki.close()} />
				<p class="mt-8 border-t border-line pt-4 text-xs text-subtle">
					From the wiki of the version you run.
					<a class="text-accent hover:underline" href={wikiSite(spot)} target="_blank" rel="noopener noreferrer">Newest version on the website</a>
				</p>
			{:else if wiki.failed}
				<p class="text-sm text-danger" role="alert">The wiki didn't load. Check that CWA is running, then try again.</p>
				<button type="button" class="btn-outline mt-3" onclick={() => wiki.loadPages().catch(() => {})}>Try again</button>
			{:else if wiki.pages}
				<p class="text-sm text-muted">This page isn't in the wiki any more. <a class="text-accent hover:underline" href="{base}/wiki">See all pages</a></p>
			{:else}
				<p class="text-sm text-muted" role="status">Opening the wiki…</p>
			{/if}
		</div>
	</aside>
{/if}

<style>
	.wiki-panel {
		animation: wiki-in 0.22s ease-out;
	}
	@keyframes wiki-in {
		from {
			opacity: 0;
			transform: translateX(1.5rem);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.wiki-panel {
			animation: none;
		}
	}
</style>
