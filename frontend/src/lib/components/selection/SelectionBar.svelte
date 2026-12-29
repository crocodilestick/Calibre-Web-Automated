<script lang="ts">
	import { goto, invalidateAll } from '$app/navigation';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { ApiError, bulk, libraries, shelves as shelvesApi, type BulkAction, type BulkResult, type LibraryChoice, type LibraryTarget } from '$api';
	import Icon, { type IconName } from '$lib/components/Icon.svelte';
	import BulkEditDialog from './BulkEditDialog.svelte';
	import MergeDialog from './MergeDialog.svelte';
	import RefreshDialog from './RefreshDialog.svelte';
	import RemoveDialog, { type RemovalKind } from '$lib/components/book/RemoveDialog.svelte';
	import { removals } from '$lib/book/removal';
	import { reloadList } from '$lib/last-place';
	import { editQueue } from '$lib/state/edit-queue.svelte';
	import { libraryLabel } from '$lib/state/library';
	import { selection } from '$lib/state/selection.svelte';
	import { session } from '$lib/state/session.svelte';

	type Panel = 'library' | 'shelf' | 'edit' | 'more' | 'convert' | null;

	let busy = $state<BulkAction | 'new_shelf' | 'library' | null>(null);
	let error = $state('');
	let notice = $state('');
	let panel = $state<Panel>(null);
	let merging = $state(false);
	let editing = $state(false);
	let fetching = $state(false);
	let removing = $state(false);
	let newShelf = $state('');
	let newShelfPublic = $state(false);
	let convertTo = $state('EPUB');

	const canEdit = $derived(session.can('edit') || session.can('admin'));
	// Merge copies formats into one book and deletes the rest (cps/api/merge.py checks both roles).
	const canMerge = $derived(canEdit && session.can('delete_books'));
	const canDownload = $derived(session.can('download'));
	const CONVERT_TARGETS = ['EPUB', 'KEPUB', 'AZW3', 'MOBI', 'PDF', 'DOCX', 'TXT'];

	// A new page (not a refresh or ?page= change) ends selection mode.
	let lastPath = '';
	$effect(() => {
		const path = page.url.pathname;
		if (lastPath && path !== lastPath) selection.exit();
		lastPath = path;
	});

	$effect(() => {
		if (!selection.active) {
			panel = null;
			error = '';
			notice = '';
		}
	});

	const shelves = $derived(
		session.shelves.filter((s) => s.is_owner || (s.is_public && session.can('edit_shelfs')))
	);
	// On a shelf the user may edit, offer to take the books off it.
	const currentShelf = $derived.by(() => {
		if (page.route.id !== '/(app)/shelves/[id]') return null;
		const id = Number(page.params.id);
		return shelves.find((s) => s.id === id) ?? null;
	});

	const targets = $derived(session.user?.library_targets ?? []);
	/** Where Remove can take the books from: your own library and the one on screen. A child also
	 *  gets the shared ones, which it can only hide books of. */
	const removable = $derived.by(() => {
		const list: LibraryChoice[] = session.myLibrary ? [session.myLibrary] : [];
		if (session.user?.is_child) return session.user.libraries?.length ? session.user.libraries : list;
		const shown = session.library;
		return shown?.can_change && shown.id !== session.myLibrary?.id ? [...list, shown] : list;
	});
	let bulkDone: BulkResult | null = null;

	async function inBulk(action: 'archive' | 'delete') {
		bulkDone = await bulk.run(action, [...selection.ids]);
	}

	async function removed(kind: RemovalKind, _message: string, library?: LibraryChoice) {
		error = notice = '';
		if (bulkDone) report(`${plural(bulkDone.ok.length)} ${kind === 'delete' ? 'deleted' : 'hidden for you'}`, bulkDone.ok, bulkDone.failed);
		else report(library?.kind === 'own' ? `${plural(selection.count)} removed from your library` : `${plural(selection.count)} removed from ${library?.name}`, [...selection.ids], []);
		bulkDone = null;
		await reloadList();
	}

	async function inLibrary(call: (ids: number[]) => Promise<string>) {
		if (!selection.count || busy) return;
		busy = 'library';
		error = notice = '';
		try {
			const ids = [...selection.ids];
			const done = await call(ids);
			report(done, ids, []);
			panel = null;
			await invalidateAll();
		} catch (e) {
			error = message(e);
		} finally {
			busy = null;
		}
	}

	const addTo = (t: LibraryTarget) =>
		inLibrary(async (ids) => {
			const r = await libraries.add(ids, [t.id]);
			if (r.offered.length) return `${t.name} will be asked about ${plural(r.offered.length)}`;
			return t.kind === 'own' ? `${plural(r.books)} added to your library` : `${plural(r.books)} added to ${t.name}`;
		});

	const ACTION_DONE: Record<BulkAction, string> = {
		read: 'marked as read',
		unread: 'marked as unread',
		archive: 'hidden for you',
		unarchive: 'no longer hidden',
		add_to_shelf: 'added to',
		remove_from_shelf: 'removed from',
		delete: 'deleted',
		send: 'queued to send',
		convert: 'queued for conversion',
		kobo_resend: 'queued for your next Kobo sync'
	};

	function plural(n: number) {
		return `${n} book${n === 1 ? '' : 's'}`;
	}

	function message(e: unknown) {
		return e instanceof ApiError || e instanceof Error ? e.message : String(e);
	}

	function toggle(p: Panel) {
		panel = panel === p ? null : p;
		error = '';
	}

	function report(done: string, ok: number[], failed: BulkResult['failed']) {
		if (failed.length) {
			const first = failed[0];
			error = `${done}; ${plural(failed.length)} failed (${first.message}${failed.length > 1 ? ', …' : ''}).`;
			// Keep only the failures selected so they can be retried.
			for (const id of ok) selection.ids.delete(id);
		} else {
			notice = `${done}.`;
			selection.clear();
		}
	}

	async function run(action: BulkAction, extra: { shelf_id?: number; to?: string } = {}, target = '') {
		if (!selection.count || busy) return;
		busy = action;
		error = '';
		notice = '';
		let result: BulkResult;
		try {
			result = await bulk.run(action, [...selection.ids], extra);
		} catch (e) {
			error = message(e);
			busy = null;
			return;
		}
		report(`${plural(result.ok.length)} ${ACTION_DONE[action]}${target ? ` “${target}”` : ''}`, result.ok, result.failed);
		panel = null;
		await invalidateAll();
		busy = null;
	}

	async function createShelf(e: SubmitEvent) {
		e.preventDefault();
		const name = newShelf.trim();
		if (!name || !selection.count || busy) return;
		busy = 'new_shelf';
		error = '';
		let id: number;
		try {
			id = (await shelvesApi.create({ name, is_public: newShelfPublic })).id;
		} catch (err) {
			error = message(err);
			busy = null;
			return;
		}
		busy = null;
		newShelf = '';
		newShelfPublic = false;
		await run('add_to_shelf', { shelf_id: id }, name);
	}

	function editOneByOne() {
		const ids = [...selection.ids];
		if (!ids.length) return;
		editQueue.start(ids, page.url.pathname + page.url.search);
		panel = null;
		goto(`${base}/book/${ids[0]}/edit`);
	}

	function onkey(e: KeyboardEvent) {
		if (e.key !== 'Escape' || !selection.active || merging || editing || fetching || removing) return;
		if (panel) panel = null;
		else selection.exit();
	}
</script>

<svelte:window onkeydown={onkey} />

{#snippet menuItem(icon: IconName, label: string, help: string, onclick: () => void, danger = false)}
	<li>
		<button
			type="button"
			class="flex w-full items-start gap-3 rounded-xl px-3 py-2 text-left hover:bg-surface-2 disabled:opacity-50 {danger ? 'text-danger' : ''}"
			disabled={!selection.count || busy !== null}
			{onclick}
		>
			<span class="mt-0.5 shrink-0"><Icon name={icon} size={16} /></span>
			<span class="min-w-0">
				<span class="block text-sm font-medium">{label}</span>
				<span class="block text-xs text-muted">{help}</span>
			</span>
		</button>
	</li>
{/snippet}

{#if selection.active}
	<!-- Room under the last plank so the bar never hides a book. -->
	<div class="h-36 sm:h-28" aria-hidden="true"></div>

	<div
		class="fixed inset-x-0 bottom-0 z-30 border-t border-accent/40 bg-sidebar/95 pb-[env(safe-area-inset-bottom)] shadow-card backdrop-blur lg:left-64"
		role="region"
		aria-label="Selected books"
	>
		{#if panel === 'library'}
			<div class="max-h-[45dvh] overflow-y-auto border-b border-line px-4 py-3 sm:px-6">
				<p class="eyebrow mb-2">Add {plural(selection.count)} to</p>
				<ul class="flex flex-wrap items-center gap-2">
					{#each targets.filter((t) => t.id !== session.libraryId) as t (t.id)}
						<li>
							<button type="button" class="chip gap-1.5 py-1 text-sm hover:border-accent hover:text-accent disabled:opacity-50" disabled={busy !== null} onclick={() => addTo(t)}>
								<Icon name="plus" size={14} />{libraryLabel(t)}{#if t.asks}<span class="text-xs text-subtle">asks first</span>{/if}
							</button>
						</li>
					{:else}
						<li class="text-sm text-muted">There is no other library.</li>
					{/each}
				</ul>
			</div>
		{:else if panel === 'shelf'}
			<div class="max-h-[45dvh] overflow-y-auto border-b border-line px-4 py-3 sm:px-6">
				<p class="eyebrow mb-2">Add {plural(selection.count)} to</p>
				<ul class="flex flex-wrap items-center gap-2">
					{#each shelves as shelf (shelf.id)}
						<li>
							<button
								type="button"
								class="chip gap-1.5 py-1 text-sm hover:border-accent hover:text-accent disabled:opacity-50"
								disabled={busy !== null}
								onclick={() => run('add_to_shelf', { shelf_id: shelf.id }, shelf.name)}
							>
								<Icon name="shelf" size={14} />{shelf.name}
							</button>
						</li>
					{/each}
					<li class="basis-full sm:basis-auto">
						<form class="flex flex-wrap items-center gap-2" onsubmit={createShelf}>
							<input
								class="input !w-52 !rounded-full !py-1"
								placeholder="New shelf…"
								aria-label="New shelf name"
								maxlength="100"
								bind:value={newShelf}
							/>
							{#if session.can('edit_shelfs')}
								<label class="flex items-center gap-1.5 text-xs text-muted">
									<input type="checkbox" class="accent-accent" bind:checked={newShelfPublic} /> Public
								</label>
							{/if}
							<button type="submit" class="btn-brass min-h-8 px-3 text-sm" disabled={!newShelf.trim() || busy !== null}>
								{busy === 'new_shelf' ? 'Creating…' : busy === 'add_to_shelf' ? 'Adding…' : 'Create & add'}
							</button>
						</form>
					</li>
				</ul>
			</div>
		{:else if panel === 'edit'}
			<div class="border-b border-line px-2 py-2 sm:px-4">
				<ul class="grid grid-cols-1 gap-1 sm:grid-cols-3">
					{@render menuItem(
						'tag',
						`Edit all ${plural(selection.count)} at once`,
						'Add or remove tags, set series, publisher, language, rating… on every selected book.',
						() => ((editing = true), (panel = null))
					)}
					{@render menuItem(
						'list_checks',
						'Edit one by one',
						`Open each book's edit page in turn, with Save & next, Skip and a counter (1 of ${selection.count}).`,
						editOneByOne
					)}
					{@render menuItem(
						'wand_sparkles',
						'Fetch metadata…',
						'Look every selected book up online again: fill gaps, or replace covers, descriptions and more.',
						() => ((fetching = true), (panel = null))
					)}
				</ul>
			</div>
		{:else if panel === 'more'}
			<div class="border-b border-line px-2 py-2 sm:px-4">
				<ul class="grid grid-cols-1 gap-1 sm:grid-cols-3">
					{#if canDownload}
						<li>
							<a
								class="flex items-start gap-3 rounded-xl px-3 py-2 hover:bg-surface-2"
								href={bulk.downloadUrl([...selection.ids])}
								download
								onclick={() => (panel = null)}
							>
								<span class="mt-0.5 shrink-0"><Icon name="download" size={16} /></span>
								<span class="min-w-0">
									<span class="block text-sm font-medium">Download as zip</span>
									<span class="block text-xs text-muted">One file per book, EPUB when there is one.</span>
								</span>
							</a>
						</li>
					{/if}
					{#if session.user?.features?.kobo_sync}
						{@render menuItem('external', 'Resend to Kobo', 'Send these again on your next Kobo sync, e.g. after a sync that timed out.', () => run('kobo_resend'))}
					{/if}
					{#if canEdit}
						{@render menuItem('sliders', 'Convert…', 'Queue a conversion to another format for each book.', () => toggle('convert'))}
					{/if}
					{#if canMerge}
						{#if selection.count >= 2}
							{@render menuItem('layers', 'Merge into one book…', 'Keep one book, copy in the formats it lacks from the others, delete the others. You confirm first.', () => (
								(merging = true), (panel = null)
							))}
						{:else}
							<li class="flex items-start gap-3 px-3 py-2 opacity-50">
								<span class="mt-0.5 shrink-0"><Icon name="layers" size={16} /></span>
								<span class="text-xs text-muted">Merge needs two or more books, e.g. the EPUB and the PDF of the same title.</span>
							</li>
						{/if}
					{/if}
				</ul>
			</div>
		{:else if panel === 'convert'}
			<div class="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3 sm:px-6">
				<p class="text-sm">Convert {plural(selection.count)} to</p>
				<select class="input !w-auto !py-1" bind:value={convertTo} aria-label="Format to convert to">
					{#each CONVERT_TARGETS as fmt (fmt)}<option value={fmt}>{fmt}</option>{/each}
				</select>
				<p class="text-xs text-muted">Books that already have it are left alone. Progress shows under Tasks.</p>
				<button type="button" class="btn-ghost ml-auto min-h-9 px-3 text-sm" onclick={() => (panel = null)}>Cancel</button>
				<button type="button" class="btn-brass min-h-9 px-4 text-sm" disabled={busy !== null} onclick={() => run('convert', { to: convertTo }, '')}>
					{busy === 'convert' ? 'Queuing…' : 'Convert'}
				</button>
			</div>
		{/if}

		{#if error || notice || selection.capped}
			<p class="px-4 pt-2 text-sm sm:px-6 {error ? 'text-danger' : notice ? 'text-success' : 'text-muted'}" role="status">
				{error || notice || 'Selection is capped at 500 books; act on these, then select the rest.'}
			</p>
		{/if}

		<div class="flex flex-wrap items-center gap-x-2 gap-y-2 px-4 py-3 sm:px-6">
			<p class="mr-auto flex items-baseline gap-2">
				<span class="font-serif text-2xl leading-none text-accent">{selection.count}</span>
				<span class="text-sm text-muted">selected</span>
				{#if selection.count}
					<button type="button" class="ml-1 text-xs text-subtle underline hover:text-fg" onclick={() => selection.clear()}>clear</button>
				{/if}
			</p>

			<div class="flex flex-wrap items-center gap-2" class:opacity-60={!selection.count}>
				{#snippet act(action: BulkAction, label: string, icon: IconName, busyLabel: string)}
					<button
						type="button"
						class="btn-outline min-h-9 gap-1.5 px-3 text-sm disabled:opacity-50"
						disabled={!selection.count || busy !== null}
						onclick={() => run(action)}
					>
						<Icon name={icon} size={15} /><span>{busy === action ? busyLabel : label}</span>
					</button>
				{/snippet}
				{#snippet open(p: Panel, label: string, icon: IconName, busyLabel = '', title = '')}
					<button
						type="button"
						class="btn-outline min-h-9 gap-1.5 px-3 text-sm disabled:opacity-50 aria-expanded:border-accent aria-expanded:text-accent"
						aria-expanded={panel === p}
						disabled={!selection.count || busy !== null}
						title={title || undefined}
						onclick={() => toggle(p)}
					>
						<Icon name={icon} size={15} /><span>{busyLabel || label}</span>
					</button>
				{/snippet}
				{@render act('read', 'Mark as read', 'check', 'Marking…')}
				{@render act('unread', 'Mark as unread', 'book_open', 'Marking…')}
				{@render act('archive', 'Hide for me', 'eye_off', 'Hiding…')}
				{@render act('unarchive', 'Unhide', 'library', 'Restoring…')}
				{@render open('shelf', 'Shelf', 'shelf', busy === 'add_to_shelf' || busy === 'new_shelf' ? 'Adding…' : '', 'Add to a shelf, or make a new shelf from these books')}
				{#if targets.length}
					{@render open('library', 'Library', 'library', busy === 'library' ? 'Working…' : '', 'Add to a library')}
				{/if}
				{#if currentShelf}
					<button
						type="button"
						class="btn-outline min-h-9 gap-1.5 px-3 text-sm disabled:opacity-50"
						disabled={!selection.count || busy !== null}
						onclick={() => run('remove_from_shelf', { shelf_id: currentShelf.id }, currentShelf.name)}
					>
						<Icon name="x" size={15} /><span>{busy === 'remove_from_shelf' ? 'Removing…' : 'Remove from shelf'}</span>
					</button>
				{/if}
				{#if canEdit}
					{@render open('edit', 'Edit', 'tag', '', 'Edit metadata of the selected books')}
				{/if}
				{#if canDownload}
					{@render act('send', 'Send', 'external', 'Sending…')}
				{/if}
				{#if canDownload || canEdit}
					{@render open('more', 'More', 'chevron_down', busy === 'convert' ? 'Queuing…' : '', 'Download as zip, convert, merge')}
				{/if}
				{#if removals(removable, session.removalAccount, selection.count).length}
					<button
						type="button"
						class="btn-outline min-h-9 gap-1.5 border-danger/50 px-3 text-sm text-danger hover:border-danger disabled:opacity-50"
						disabled={!selection.count || busy !== null}
						onclick={() => ((removing = true), (panel = null))}
					>
						<Icon name="x" size={15} /><span>Remove…</span>
					</button>
				{/if}
				<button type="button" class="btn-ghost min-h-9 px-3 text-sm" onclick={() => selection.exit()}>Done</button>
			</div>
		</div>
	</div>

	<MergeDialog bind:open={merging} ids={[...selection.ids]} ondone={() => selection.exit()} />
	<RemoveDialog
		bind:open={removing}
		ids={[...selection.ids]}
		title={plural(selection.count)}
		libraries={removable}
		account={session.removalAccount}
		hide={() => inBulk('archive')}
		destroy={() => inBulk('delete')}
		ondone={removed}
	/>
	<RefreshDialog bind:open={fetching} ids={[...selection.ids]} />
	<BulkEditDialog
		bind:open={editing}
		ids={[...selection.ids]}
		ondone={(ok, failed) => report(`${plural(ok.length)} updated`, ok, failed)}
	/>
{/if}
