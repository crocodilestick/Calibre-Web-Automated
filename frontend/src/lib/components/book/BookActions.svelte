<script lang="ts">
	import { base } from '$app/paths';
	import { goto, invalidate, invalidateAll } from '$app/navigation';
	import { edit } from '$lib/api/edit';
	import { leaveRemovedBook } from '$lib/last-place';
	import { removals } from '$lib/book/removal';
	import { actions, type BookDetail, type ReadStatus, type Shelf } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import ActionSection from './ActionSection.svelte';
	import BookLibraries from './BookLibraries.svelte';
	import InlineNote from './InlineNote.svelte';
	import RemoveDialog, { type RemovalKind } from './RemoveDialog.svelte';

	let {
		book,
		readStatus = $bindable(),
		archived = $bindable()
	}: { book: BookDetail; readStatus: ReadStatus; archived: boolean } = $props();

	// cps/constants.py EXTENSIONS_CONVERT_FROM / _TO (tests/unit/test_conversion_formats.py keeps them in step).
	const CONVERT_FROM = new Set([
		'epub', 'kepub', 'azw3', 'azw', 'azw4', 'mobi', 'prc', 'pdf', 'docx', 'docm', 'odt', 'rtf', 'fb2', 'fbz', 'lit', 'lrf',
		'pdb', 'pml', 'pmlz', 'rb', 'snb', 'tcr', 'txt', 'txtz', 'text', 'md', 'markdown', 'textile', 'htmlz', 'html', 'htm',
		'xhtml', 'xhtm', 'shtml', 'shtm', 'zip', 'cbz', 'cbr', 'cb7', 'cbc', 'chm', 'djvu', 'djv'
	]);
	const CONVERT_TO = ['epub', 'kepub', 'azw3', 'mobi', 'pdf', 'docx', 'rtf', 'fb2', 'txt', 'htmlz', 'lit', 'lrf'];

	const loggedIn = $derived(session.loggedIn);
	const canEdit = $derived(session.can('edit') || session.can('admin'));
	const ownFormats = $derived(book.formats.map((f) => f.format.toLowerCase()));
	const hasEpub = $derived(ownFormats.includes('epub'));

	// ---- Read / hide (the API calls it archived) -------------------------------------------------------
	const readTask = new Task();
	const archiveTask = new Task();

	async function toggleRead() {
		const target: ReadStatus = readStatus === 'finished' ? 'unread' : 'finished';
		const r = await readTask.run(() => actions.setRead(book.id, target), target === 'finished' ? 'Marked as read' : 'Marked as unread');
		if (r) readStatus = r.read_status;
	}
	async function toggleArchive() {
		const target = !archived;
		const r = await archiveTask.run(() => actions.setArchived(book.id, target), target ? 'Hidden for you' : 'Back in the stacks');
		if (r) archived = r.archived;
	}

	// ---- Remove ----------------------------------------------------------------
	const removeTask = new Task();
	let removing = $state(false);
	const canRemove = $derived(removals(book.in_libraries, session.removalAccount, 1, archived).length > 0);

	async function removed(kind: RemovalKind, message: string) {
		if (kind === 'hide') archived = true;
		// Deleted, or a child took it out of the only library that showed it: this page is gone.
		if (kind === 'delete' || (kind === 'library' && session.user?.is_child && book.in_libraries.length < 2))
			return leaveRemovedBook();
		removeTask.done = message;
		if (kind === 'library') await invalidateAll();
	}

	// ---- Shelves ---------------------------------------------------------------
	/** classic shelf.check_shelf_edit_permissions */
	function editable(s: Shelf) {
		return s.is_public ? session.can('edit_shelfs') : s.is_owner;
	}
	const editableShelves = $derived(session.shelves.filter(editable));
	/** shelf id -> on shelf. Seeded from book.shelf_ids, then kept locally after add/remove. */
	let membership = $derived<Record<number, boolean>>(
		Object.fromEntries((book.shelf_ids ?? []).map((id) => [id, true]))
	);
	const shelfTask = new Task();
	let shelfBusy = $state<number | null>(null);

	async function toggleShelf(s: Shelf) {
		shelfBusy = s.id;
		const on = membership[s.id];
		const ok = await shelfTask.run(async () => {
			if (on) {
				await actions.removeFromShelf(s.id, book.id);
			} else {
				await actions.addToShelf(s.id, [book.id]);
			}
			return true;
		}, on ? `Removed from ${s.name}` : `Added to ${s.name}`);
		if (ok) {
			membership = { ...membership, [s.id]: !on };
			invalidate('app:session');
		} else if (on && shelfTask.error && /not on this shelf/i.test(shelfTask.error)) {
			membership = { ...membership, [s.id]: false };
		}
		shelfBusy = null;
	}

	// ---- Convert / EPUB Fixer --------------------------------------------------
	const pluginReads = $derived(new Set(book.formats.filter((f) => f.plugin_reads).map((f) => f.format.toLowerCase())));
	const convertFrom = $derived(ownFormats.filter((f) => CONVERT_FROM.has(f) || pluginReads.has(f)));
	const convertTo = $derived(CONVERT_TO.filter((f) => !ownFormats.includes(f)));
	let fromFormat = $state('');
	let toFormat = $state('');
	$effect(() => {
		if (!convertFrom.includes(fromFormat)) fromFormat = convertFrom.includes('epub') ? 'epub' : (convertFrom[0] ?? '');
		if (!convertTo.includes(toFormat)) toFormat = convertTo[0] ?? '';
	});
	const convertTask = new Task();
	const fixerTask = new Task();

	async function convert(e: SubmitEvent) {
		e.preventDefault();
		if (!fromFormat || !toFormat) return;
		const r = await convertTask.run(() => actions.convert(book.id, fromFormat, toFormat));
		if (r) {
			const t = r.tasks[r.tasks.length - 1];
			convertTask.done = `Conversion ${r.from} → ${r.to} queued` + (t ? ` · ${t.status}` : '') + '. The new format appears once the task finishes.';
		}
	}
	async function runFixer() {
		const r = await fixerTask.run(() => actions.epubFixer(book.id));
		if (r) fixerTask.done = r.message || 'EPUB Fixer started';
	}
</script>

{#if loggedIn}<BookLibraries {book} />{/if}

{#if loggedIn || canEdit}
	<section aria-label="Book actions" class="mt-6 border-t border-line pt-5">
		<h2 class="eyebrow mb-3">On your shelf</h2>

		<div class="grid grid-cols-2 gap-2">
			{#if session.can('edit')}
				<a class="btn-brass px-3 {canRemove ? '' : 'col-span-2'}" href="{base}/book/{book.id}/edit"><Icon name="pencil" size={15} />Edit book</a>
			{/if}
			{#if canRemove}
				<button type="button" class="btn-brass px-3 {session.can('edit') ? '' : 'col-span-2'}" onclick={() => (removing = true)}>
					<Icon name="x" size={15} />Remove…
				</button>
			{/if}
			{#if loggedIn}
				<button type="button" class="btn-brass px-3" onclick={toggleRead} disabled={readTask.busy} aria-pressed={readStatus === 'finished'}>
					<Icon name="check" size={15} />{readTask.busy ? 'Saving…' : readStatus === 'finished' ? 'Mark unread' : 'Mark read'}
				</button>
				<button type="button" class="btn-brass px-3" onclick={toggleArchive} disabled={archiveTask.busy} aria-pressed={archived}>
					<Icon name="eye_off" size={15} />{archiveTask.busy ? 'Saving…' : archived ? 'Unhide' : 'Hide for me'}
				</button>
			{/if}
		</div>
		<InlineNote task={readTask} />
		<InlineNote task={archiveTask} />
		<InlineNote task={removeTask} />

		{#if loggedIn}
			<ActionSection title="Shelves" icon="shelf">
				{#if editableShelves.length === 0}
					<p class="text-sm text-subtle">
						No shelves you can add to yet. <a class="text-accent hover:underline" href="{base}/shelves">Make one</a>.
					</p>
				{:else}
					<ul class="flex flex-col gap-1">
						{#each editableShelves as s (s.id)}
							{@const on = membership[s.id]}
							<li>
								<button
									type="button"
									class="flex min-h-10 w-full items-center gap-3 rounded-md border px-3 py-2 text-left text-sm transition-colors disabled:opacity-60 {on
										? 'border-accent/60 bg-accent-soft text-accent'
										: 'border-line hover:bg-surface-2'}"
									disabled={shelfBusy !== null}
									aria-pressed={on ?? false}
									onclick={() => toggleShelf(s)}
								>
									<span class="h-6 w-1.5 shrink-0 rounded-sm {on ? 'bg-accent' : 'bg-wood'}" aria-hidden="true"></span>
									<span class="min-w-0 flex-1 truncate">{s.name}</span>
									<span class="shrink-0 text-xs {on ? '' : 'text-subtle'}">
										{#if shelfBusy === s.id}…
										{:else if on}<Icon name="check" size={14} />On shelf
										{:else}Add{/if}
									</span>
								</button>
							</li>
						{/each}
					</ul>
				{/if}
				<InlineNote task={shelfTask} />
			</ActionSection>
		{/if}


		{#if canEdit}
			<ActionSection title="Convert & fix" icon="sparkles">
				{#if !convertFrom.length}
					<p class="text-sm text-subtle">No format of this book can be converted.</p>
				{:else if !convertTo.length}
					<p class="text-sm text-subtle">This book already has every target format.</p>
				{:else}
					<form class="flex flex-col gap-2" onsubmit={convert}>
						<div class="grid grid-cols-[1fr_auto_1fr] items-end gap-2">
							<label class="flex min-w-0 flex-col gap-1 text-xs text-subtle">
								From
								<select class="input uppercase" bind:value={fromFormat}>
									{#each convertFrom as f (f)}<option value={f}>{f.toUpperCase()}</option>{/each}
								</select>
							</label>
							<span class="pb-2 text-subtle" aria-hidden="true">→</span>
							<label class="flex min-w-0 flex-col gap-1 text-xs text-subtle">
								To
								<select class="input uppercase" bind:value={toFormat}>
									{#each convertTo as f (f)}<option value={f}>{f.toUpperCase()}</option>{/each}
								</select>
							</label>
						</div>
						<button class="btn-outline" disabled={convertTask.busy || !fromFormat || !toFormat}>
							{convertTask.busy ? 'Queuing…' : 'Convert'}
						</button>
					</form>
				{/if}
				<InlineNote task={convertTask} />

				<div class="mt-4 border-t border-line pt-3">
					<p class="mb-2 text-xs text-subtle">EPUB Fixer repairs encoding, language and link problems that stop Kindles accepting an EPUB.</p>
					<button type="button" class="btn-outline w-full" onclick={runFixer} disabled={!hasEpub || fixerTask.busy}>
						{fixerTask.busy ? 'Starting…' : hasEpub ? 'Run EPUB Fixer' : 'No EPUB to fix'}
					</button>
					<InlineNote task={fixerTask} />
				</div>
			</ActionSection>
		{/if}
	</section>
{/if}

<RemoveDialog
	bind:open={removing}
	ids={[book.id]}
	title="“{book.title}”"
	libraries={book.in_libraries}
	hidden={archived}
	account={session.removalAccount}
	hide={() => actions.setArchived(book.id, true)}
	destroy={() => edit.remove(book.id)}
	ondone={removed}
/>
