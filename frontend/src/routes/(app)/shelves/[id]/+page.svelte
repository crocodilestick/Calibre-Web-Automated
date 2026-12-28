<script lang="ts">
	import { goto, invalidate, invalidateAll } from '$app/navigation';
	import { base } from '$app/paths';
	import { BULK_MAX, bulk, shelves, type ShelfDownloads } from '$api';
	import { formatBytes } from '$lib/format';
	import { session } from '$lib/state/session.svelte';
	import BookGrid from '$lib/components/BookGrid.svelte';
	import BookToolbar from '$lib/components/BookToolbar.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import SortSelect from '$lib/components/SortSelect.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import ArrangeBooks from '$lib/components/shelves/ArrangeBooks.svelte';
	import ConfirmButton from '$lib/components/shelves/ConfirmButton.svelte';
	import ShelfForm from '$lib/components/shelves/ShelfForm.svelte';
	import { canEditShelf } from '$lib/components/shelves/permissions';
	import { Task } from '$lib/task.svelte';
	import Badge from '../Badge.svelte';
	import KoboSyncPill from '$lib/components/shelves/KoboSyncPill.svelte';
	import { SHELF_SORTS, bookCount } from '../shelf-sorts';

	let { data } = $props();
	const shelf = $derived(data.shelf);
	const editable = $derived(canEditShelf(shelf));

	let mode = $state<'view' | 'edit' | 'arrange'>('view');
	const del = new Task();

	// "Download all": every book's files, like the classic shelf download view (shelfdown.html).
	let downloadsOpen = $state(false);
	let downloads = $state<ShelfDownloads | null>(null);
	const dl = new Task();
	async function toggleDownloads() {
		downloadsOpen = !downloadsOpen;
		if (downloadsOpen && downloads?.id !== shelf.id) {
			downloads = (await dl.run(() => shelves.downloads(shelf.id))) ?? null;
		}
	}

	// Leaving for another shelf closes any open panel.
	let lastId = $state(0);
	$effect.pre(() => {
		if (shelf.id !== lastId) {
			lastId = shelf.id;
			mode = 'view';
			downloadsOpen = false;
			downloads = null;
		}
	});

	/** Refresh this page and the sidebar's shelf list. */
	async function refresh() {
		await Promise.all([invalidate('app:session'), invalidateAll()]);
	}

	async function deleteShelf() {
		const ok = await del.run(async () => {
			await shelves.remove(shelf.id);
			return true;
		});
		if (ok) {
			await invalidate('app:session');
			await goto(`${base}/shelves`);
		}
	}

	const matching = $derived({
		total: shelf.books.total,
		fetch: (page: number, per_page: number) => shelves.get(shelf.id, { page, per_page, sort: shelf.sort }).then((s) => s.books)
	});
</script>

<svelte:head><title>{shelf.name} · CWA</title></svelte:head>

{#snippet bookTools()}<BookToolbar items={shelf.books.items} {matching} part="switches" />{/snippet}

<PageHeader title={shelf.name} subtitle={bookCount(shelf.count)} tools={mode === 'arrange' ? undefined : bookTools}>
	{#snippet actions()}
		{#if editable && mode === 'view'}
			<button class="btn-outline py-1.5" onclick={() => (mode = 'edit')}>
				<Icon name="tag" size={16} /> Edit
			</button>
			<button class="btn-outline py-1.5" onclick={() => (mode = 'arrange')} disabled={!shelf.count}>
				<Icon name="layers" size={16} /> Arrange
			</button>
		{/if}
		{#if mode === 'view' && session.can('download') && shelf.count}
			<button class="btn-outline py-1.5" onclick={toggleDownloads} aria-expanded={downloadsOpen}>
				<Icon name="download" size={16} /> Download all
			</button>
		{/if}
		{#if mode !== 'arrange'}<SortSelect value={shelf.sort} options={SHELF_SORTS} />{/if}
	{/snippet}
</PageHeader>

{#if shelf.is_public || !shelf.is_owner || shelf.kobo_sync}
	<div class="-mt-3 mb-6 flex flex-wrap gap-1.5">
		{#if shelf.is_public}<Badge icon="globe">Public</Badge>{/if}
		{#if !shelf.is_owner}<Badge icon="users" title="Shared by another user">Shared</Badge>{/if}
		{#if shelf.kobo_sync}<KoboSyncPill />{/if}
	</div>
{/if}

{#if downloadsOpen && mode === 'view'}
	<section class="ns ns-shelf mx-1.5 mb-10" aria-label="Download all books" aria-busy={dl.busy}>
		<div class="mb-3 flex items-center justify-between gap-3">
			<p class="ns-eyebrow">Download all</p>
			<button class="btn-ghost py-1 text-sm" onclick={() => (downloadsOpen = false)}>
				<Icon name="x" size={14} /> Close
			</button>
		</div>
		{#if dl.busy}
			<p class="text-sm text-muted">Gathering files…</p>
		{:else if dl.error}
			<Notice kind="error">{dl.error}</Notice>
		{:else if downloads && !downloads.items.length}
			<p class="text-sm text-muted">No books you can download on this shelf.</p>
		{:else if downloads}
			{#if downloads.items.length <= BULK_MAX}
				<!-- #349: the whole shelf as one zip (one file per book, EPUB when there is one). -->
				<a class="ns-btn mb-2 w-fit" href={bulk.downloadUrl(downloads.items.map((b) => b.id))} download>
					<Icon name="download" size={15} />Download all {downloads.items.length} as zip
				</a>
			{/if}
			<ul class="divide-y divide-line">
				{#each downloads.items as book (book.id)}
					<li class="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
						<div class="min-w-0">
							<a href="{base}/book/{book.id}" class="block truncate font-serif text-lg hover:text-accent">{book.title}</a>
							<p class="truncate text-xs text-muted">{book.authors.join(', ')}</p>
						</div>
						<div class="flex shrink-0 flex-wrap gap-1.5">
							{#each book.formats as f (f.format)}
								<a class="ns-btn !py-1 text-xs" href={f.download_url} download>
									<Icon name="download" size={14} />{f.format}
									{#if f.size}<span class="text-subtle">{formatBytes(f.size)}</span>{/if}
								</a>
							{:else}
								<span class="text-xs text-subtle">No files</span>
							{/each}
						</div>
					</li>
				{/each}
			</ul>
		{/if}
	</section>
{/if}

{#if editable && mode === 'edit'}
	<section class="mb-10 max-w-xl rounded-xl border border-line bg-surface p-4 sm:p-5" aria-label="Edit shelf">
		{#key shelf.id}
			<ShelfForm
				{shelf}
				onsaved={async () => {
					mode = 'view';
					await refresh();
				}}
				oncancel={() => (mode = 'view')}
			/>
		{/key}
		<div class="mt-6 border-t border-line pt-4">
			<p class="eyebrow mb-2">Danger zone</p>
			{#if del.error}<Notice kind="error">{del.error}</Notice>{/if}
			<ConfirmButton
				busy={del.busy}
				question="Delete “{shelf.name}”? The books stay in the library."
				confirmLabel="Delete shelf"
				onconfirm={deleteShelf}
			>
				<Icon name="x" size={16} /> Delete shelf
			</ConfirmButton>
		</div>
	</section>
{/if}

{#if editable && mode === 'arrange'}
	{#key shelf.id}
		<ArrangeBooks shelfId={shelf.id} onchanged={refresh} ondone={() => (mode = 'view')} />
	{/key}
{:else}
	<BookGrid items={shelf.books.items} {matching} inHeader empty="This shelf is empty." bookends />
	<Pager page={shelf.books.page} pages={shelf.books.pages} />
{/if}
