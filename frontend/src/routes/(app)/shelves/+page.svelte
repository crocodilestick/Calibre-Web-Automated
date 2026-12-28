<script lang="ts">
	import { goto, invalidate, replaceState } from '$app/navigation';
	import { page } from '$app/state';
	import { base } from '$app/paths';
	import type { Shelf } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import ShelfForm from '$lib/components/shelves/ShelfForm.svelte';
	import { session } from '$lib/state/session.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import { colorsFor } from '$lib/spines';
	import Badge from './Badge.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import { bookCount } from './shelf-sorts';

	let { data } = $props();

	let creating = $state(false);

	// /shelves?new (the sidebar's plus) opens the form, then drops the flag from the address.
	$effect(() => {
		if (!page.url.searchParams.has('new')) return;
		creating = true;
		const url = new URL(page.url);
		url.searchParams.delete('new');
		// The router isn't ready while the page mounts.
		setTimeout(() => replaceState(url, page.state));
	});

	async function created(shelf: Shelf) {
		creating = false;
		await invalidate('app:session');
		await goto(`${base}/shelves/${shelf.id}`);
	}

	const heading = 'eyebrow mb-6';
	const grid = 'grid grid-cols-1 gap-x-8 gap-y-12 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4';
	const empty = 'rounded-xl border border-dashed border-line px-6 py-12 text-center font-serif text-lg text-muted italic';

	/** A few spines to stand on a shelf's card: one per book, up to nine. */
	function spines(seed: string | number, name: string, count: number | null) {
		const n = Math.min(count ?? 5, 9);
		return Array.from({ length: n }, (_, i) => ({
			bg: colorsFor(`${seed}-${i}`, name)[0],
			w: 15 + ((i * 7 + name.length) % 11),
			h: 70 + ((i * 23 + name.length * 13) % 44)
		}));
	}
</script>

<svelte:head><title>Shelves · CWA</title></svelte:head>

<PageHeader heading="The *shelves.*" subtitle="Your shelves, shelves shared with everyone, and magic shelves">
	{#snippet actions()}
		{#if session.loggedIn}
			<button class="btn-primary" onclick={() => (creating = !creating)} aria-expanded={creating}>
				<Icon name="shelf" size={16} /> New shelf
			</button>
			<a class="btn-outline" href="{base}/magic-shelves/new"><Icon name="sparkles" size={16} /> New magic shelf</a>
		{/if}
	{/snippet}
</PageHeader>

{#if creating}
	<section class="mb-12 max-w-xl rounded-xl border border-line bg-surface p-4 sm:p-5" aria-label="New shelf">
		<ShelfForm onsaved={created} oncancel={() => (creating = false)} />
	</section>
{/if}

{#snippet plate(name: string, count: number | null)}
	<span
		class="mx-auto -mt-px flex max-w-[90%] min-w-[60%] flex-col items-center rounded-b-md bg-[#c59a3f] px-3.5 pt-1.5 pb-2 text-[#1a140a] shadow-[inset_0_1px_0_#e8c672,0_4px_10px_rgb(0_0_0/0.35)]"
	>
		<span class="max-w-full truncate font-serif text-lg leading-tight" title={name}>{name}</span>
		{#if count !== null}
			<span class="text-[0.65rem] tracking-[0.1em] uppercase tabular-nums">{bookCount(count)}</span>
		{/if}
	</span>
{/snippet}

<section aria-labelledby="shelves-heading" class="mb-14">
	<h2 id="shelves-heading" class={heading}>Your shelves</h2>
	{#if data.shelves.length}
		<ul class={grid}>
			{#each data.shelves as shelf (shelf.id)}
				<li>
					<a href="{base}/shelves/{shelf.id}" class="group flex flex-col" data-sveltekit-preload-data="hover">
						<!-- A short run of this shelf's books between brass bookends. -->
						<span class="flex h-32 items-end justify-center gap-[3px] px-2" aria-hidden="true">
							<span class="bookend mr-1"></span>
							{#each spines(shelf.id, shelf.name, shelf.count) as b, i (i)}
								<span
									class="block rounded-t-[3px] shadow-[inset_-5px_0_0_rgb(0_0_0/0.18)] ring-1 ring-edge transition-transform group-hover:-translate-y-1"
									style="width:{b.w}px;height:{b.h}px;background:{b.bg};transition-delay:{i * 25}ms"
								></span>
							{:else}
								<span class="mb-3 px-6 font-serif text-sm text-subtle italic">empty</span>
							{/each}
							<span class="bookend ml-1 -scale-x-100"></span>
						</span>
						<span class="plank h-2.5" aria-hidden="true"></span>
						{@render plate(shelf.name, shelf.count)}
						{#if shelf.is_public || !shelf.is_owner || shelf.kobo_sync}
							<span class="mt-3 flex flex-wrap justify-center gap-1.5">
								{#if shelf.is_public}<Badge icon="globe">Public</Badge>{/if}
								{#if !shelf.is_owner}<Badge icon="users" title="Shared by another user">Shared</Badge>{/if}
								{#if shelf.kobo_sync}<Badge icon="download" title="Synced to Kobo devices">Kobo sync</Badge>{/if}
							</span>
						{/if}
					</a>
				</li>
			{/each}
		</ul>
	{:else}
		<p class={empty}>No shelves yet. Shelves you create, and public shelves of other users, show up here.</p>
	{/if}
</section>

<section id="magic" aria-labelledby="magic-heading" class="scroll-mt-20">
	<h2 id="magic-heading" class={heading}>Magic shelves</h2>
	{#if data.magicShelves.length}
		<ul class={grid}>
			{#each data.magicShelves as shelf (shelf.id)}
				<li>
					<a href="{base}/magic-shelves/{shelf.id}" class="group flex flex-col" data-sveltekit-preload-data="hover">
						<!-- Magic shelves fill themselves, so their books are drawn as brass outlines. -->
						<span class="relative flex h-32 items-end justify-center gap-[3px] px-2" aria-hidden="true">
							<span class="absolute top-1 right-3 text-accent opacity-80"><MagicShelfIcon icon={shelf.icon} /></span>
							{#each spines(`m${shelf.id}`, shelf.name, shelf.count) as b, i (i)}
								<span
									class="block rounded-t-[3px] border border-b-0 border-dashed border-accent/70 bg-accent/5 transition-transform group-hover:-translate-y-1 group-hover:bg-accent/15"
									style="width:{b.w}px;height:{b.h}px;transition-delay:{i * 25}ms"
								></span>
							{:else}
								<span class="mb-3 px-6 font-serif text-sm text-subtle italic">nothing matches yet</span>
							{/each}
						</span>
						<span class="plank h-2.5" aria-hidden="true"></span>
						{@render plate(shelf.name, shelf.count)}
						{#if shelf.is_system || shelf.is_public}
							<span class="mt-3 flex flex-wrap justify-center gap-1.5">
								{#if shelf.is_system}<Badge icon="sparkles" title="Built-in shelf">System</Badge>{/if}
								{#if shelf.is_public}<Badge icon="globe">Public</Badge>{/if}
							</span>
						{/if}
					</a>
				</li>
			{/each}
		</ul>
	{:else}
		<p class={empty}>No magic shelves. Magic shelves fill themselves from rules: create one with “New magic shelf”.</p>
	{/if}
</section>

<style>
	.bookend {
		display: block;
		width: 22px;
		height: 64px;
		flex-shrink: 0;
		background: #c59a3f;
		clip-path: polygon(0 0, 30% 0, 30% 82%, 100% 82%, 100% 100%, 0 100%);
	}
</style>
