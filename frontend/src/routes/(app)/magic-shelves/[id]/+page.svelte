<script lang="ts">
	import { untrack } from 'svelte';
	import { goto, invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { shelves } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import ConfirmButton from '$lib/components/shelves/ConfirmButton.svelte';
	import MagicShelfForm from '$lib/components/shelves/MagicShelfForm.svelte';
	import { canDeleteMagic, canEditMagic, canHideMagic } from '$lib/components/shelves/permissions';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import BookGrid from '$lib/components/BookGrid.svelte';
	import BookToolbar from '$lib/components/BookToolbar.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import SortSelect from '$lib/components/SortSelect.svelte';
	import Badge from '../../shelves/Badge.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import { MAGIC_SHELF_SORTS, bookCount } from '../../shelves/shelf-sorts';
	import { MAGIC_SHELF_DEP, requestRefresh } from './refresh';

	let { data } = $props();
	const shelf = $derived(data.shelf);

	let refreshing = $state(false);
	let editing = $state(false);
	const del = new Task();
	const vis = new Task();

	const editable = $derived(canEditMagic(shelf));
	const deletable = $derived(canDeleteMagic(shelf));
	const hideable = $derived(canHideMagic(shelf));
	// The sidebar list leaves hidden shelves out, so a shelf missing from it is hidden.
	const hidden = $derived(!session.magicShelves.some((s) => s.id === shelf.id));

	// The sidebar's count is up to five minutes old; this one was just made.
	$effect(() => {
		const { id, count } = shelf;
		untrack(() => {
			const listed = session.magicShelves.find((s) => s.id === id);
			if (listed && count !== undefined) listed.count = count;
		});
	});

	let lastId = $state(0);
	$effect.pre(() => {
		if (shelf.id !== lastId) {
			lastId = shelf.id;
			editing = false;
		}
	});

	async function saved() {
		editing = false;
		requestRefresh();
		await Promise.all([invalidate('app:session'), invalidate(MAGIC_SHELF_DEP)]);
	}

	async function deleteShelf() {
		const ok = await del.run(async () => {
			await shelves.magic.remove(shelf.id);
			return true;
		});
		if (ok) {
			await invalidate('app:session');
			await goto(`${base}/shelves#magic`);
		}
	}

	async function toggleHidden() {
		const res = await vis.run(() => (hidden ? shelves.magic.unhide(shelf.id) : shelves.magic.hide(shelf.id)));
		if (res) await invalidate('app:session');
	}

	async function refresh() {
		refreshing = true;
		try {
			requestRefresh();
			await invalidate(MAGIC_SHELF_DEP);
		} finally {
			refreshing = false;
		}
	}

	const matching = $derived({
		total: shelf.books.total,
		fetch: (page: number, per_page: number) => shelves.magic.books(shelf.id, { page, per_page, sort: shelf.sort }).then((s) => s.books)
	});
</script>

<svelte:head><title>{shelf.name} · CWA</title></svelte:head>

<PageHeader title={shelf.name} subtitle={bookCount(shelf.books.total)}>
	{#snippet actions()}
		<button
			class="btn-outline py-1.5"
			onclick={refresh}
			disabled={refreshing}
			title="Re-run the shelf's rules instead of using cached results"
		>
			<Icon name="sparkles" size={16} class={refreshing ? 'animate-pulse' : ''} />
			{refreshing ? 'Refreshing…' : 'Refresh'}
		</button>
		{#if editable && !editing}
			<button class="btn-outline py-1.5" onclick={() => (editing = true)}><Icon name="tag" size={16} /> Edit</button>
		{/if}
		{#if hideable}
			<button
				class="btn-outline py-1.5"
				onclick={toggleHidden}
				disabled={vis.busy}
				title={hidden ? 'Show this shelf in your sidebar again' : 'Remove this shelf from your sidebar'}
			>
				{vis.busy ? 'Working…' : hidden ? 'Unhide' : 'Hide'}
			</button>
		{/if}
		<SortSelect value={shelf.sort} options={MAGIC_SHELF_SORTS} />
	{/snippet}
	{#snippet tools()}<BookToolbar items={shelf.books.items} {matching} part="switches" />{/snippet}
</PageHeader>

<div class="-mt-3 mb-6 flex flex-wrap items-center gap-1.5">
	<span class="grid size-6 place-items-center text-accent"><MagicShelfIcon icon={shelf.icon} size={16} /></span>
	<Badge>Magic shelf</Badge>
	{#if shelf.is_system}<Badge icon="sparkles" title="Built-in shelf">System</Badge>{/if}
	{#if shelf.is_public}<Badge icon="globe">Public</Badge>{/if}
</div>

{#if vis.error}<Notice kind="error">{vis.error}</Notice>{/if}
{#if hideable && hidden}
	<Notice>This shelf is hidden from your sidebar and shelf list.</Notice>
{/if}

{#if editing}
	<section class="mb-10 max-w-3xl rounded-xl border border-line bg-surface p-4 sm:p-5" aria-label="Edit magic shelf">
		{#key shelf.id}
			<MagicShelfForm {shelf} onsaved={saved} oncancel={() => (editing = false)} />
		{/key}
		{#if deletable}
			<div class="mt-6 border-t border-line pt-4">
				<p class="eyebrow mb-2">Danger zone</p>
				{#if del.error}<Notice kind="error">{del.error}</Notice>{/if}
				<ConfirmButton
					busy={del.busy}
					question="Delete “{shelf.name}”? Books are not affected."
					confirmLabel="Delete magic shelf"
					onconfirm={deleteShelf}
				>
					<Icon name="x" size={16} /> Delete magic shelf
				</ConfirmButton>
			</div>
		{/if}
	</section>
{/if}

{#if deletable && !editable && !editing}
	<div class="mb-6">
		{#if del.error}<Notice kind="error">{del.error}</Notice>{/if}
		<ConfirmButton busy={del.busy} question="Delete “{shelf.name}”?" confirmLabel="Delete magic shelf" onconfirm={deleteShelf}>
			<Icon name="x" size={16} /> Delete
		</ConfirmButton>
	</div>
{/if}

<BookGrid items={shelf.books.items} {matching} inHeader empty="No books match this shelf's rules." />
<Pager page={shelf.books.page} pages={shelf.books.pages} />
