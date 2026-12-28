<script lang="ts">
	// The classic books table (/table): every book as an editable row, for editors.
	import '$lib/night-shelf/night-shelf.css';
	import { base } from '$app/paths';
	import { ApiError, table, TABLE_BULK_MAX, type TableBulkResult, type TableRow, type TableSort, type TableValue } from '$api';
	import { session } from '$lib/state/session.svelte';
	import CellEditor from '$lib/components/table/CellEditor.svelte';
	import BulkPanel from '$lib/components/table/BulkPanel.svelte';
	import RefreshDialog from '$lib/components/selection/RefreshDialog.svelte';
	import { cellValue, display, specFor, type ColumnSpec } from '$lib/components/table/columns';
	import { spineColor } from '$lib/night-shelf/spine';

	const PER_PAGE = 50;
	const canEdit = $derived(session.can('edit') || session.can('admin'));

	let rows = $state<TableRow[]>([]);
	let specs = $state<ColumnSpec[]>([]);
	let visible = $state<Record<string, boolean>>({});
	let total = $state(0);
	let totalUnfiltered = $state(0);
	let pages = $state(1);
	let page = $state(1);
	let sort = $state<TableSort>('timestamp');
	let order = $state<'asc' | 'desc'>('desc');
	let search = $state('');
	let query = $state('');
	let loading = $state(true);
	let loadError = $state('');
	let reloadTick = $state(0);

	let selected = $state<number[]>([]);
	let bulkOpen = $state(false);
	let fetching = $state(false);
	let pickerOpen = $state(false);
	let settingsError = $state('');

	type CellState = { status: 'saving' } | { status: 'saved' } | { status: 'error'; message: string };
	let editing = $state<string | null>(null);
	let cells = $state<Record<string, CellState>>({});
	let swapping = $state<number | null>(null);
	let rowErrors = $state<Record<number, string>>({});

	const shown = $derived(specs.filter((s) => visible[s.key]));
	const allOnPage = $derived(rows.length > 0 && rows.every((r) => selected.includes(r.id)));

	// Debounced search: a new term starts from page 1.
	$effect(() => {
		const term = search.trim();
		const timer = setTimeout(() => {
			if (term !== query) {
				query = term;
				page = 1;
			}
		}, 300);
		return () => clearTimeout(timer);
	});

	// Another library in the top bar: its books, from page 1, with nothing selected.
	let shownLibrary = session.libraryId;
	$effect.pre(() => {
		if (session.libraryId === shownLibrary) return;
		shownLibrary = session.libraryId;
		page = 1;
		selected = [];
		reloadTick++;
	});

	$effect(() => {
		if (!canEdit) return;
		const params = { page, per_page: PER_PAGE, sort, order, q: query };
		void reloadTick;
		const controller = new AbortController();
		loading = true;
		table
			.list(params, { signal: controller.signal })
			.then((res) => {
				rows = res.items;
				total = res.total;
				totalUnfiltered = res.total_unfiltered;
				pages = res.pages;
				specs = res.columns.map(specFor);
				visible = res.visible;
				loadError = '';
				loading = false;
			})
			.catch((e) => {
				if (controller.signal.aborted) return;
				loadError = e instanceof ApiError ? e.message : 'Could not reach the server.';
				loading = false;
			});
		return () => controller.abort();
	});

	function sortBy(spec: ColumnSpec) {
		if (!spec.sort) return;
		if (sort === spec.sort) order = order === 'asc' ? 'desc' : 'asc';
		else {
			sort = spec.sort;
			order = 'asc';
		}
		page = 1;
	}

	const cellKey = (row: TableRow, spec: ColumnSpec) => `${row.id}:${spec.key}`;

	function replaceRow(next: TableRow) {
		rows = rows.map((r) => (r.id === next.id ? next : r));
	}

	async function save(row: TableRow, spec: ColumnSpec, value: TableValue) {
		const key = cellKey(row, spec);
		editing = null;
		cells[key] = { status: 'saving' };
		try {
			replaceRow(await table.editCell(row.id, { [spec.key]: value }));
			cells[key] = { status: 'saved' };
			setTimeout(() => {
				if (cells[key]?.status === 'saved') delete cells[key];
			}, 1500);
		} catch (e) {
			cells[key] = { status: 'error', message: e instanceof ApiError ? e.message : 'Could not reach the server.' };
		}
	}

	async function swap(row: TableRow) {
		if (swapping) return;
		swapping = row.id;
		delete rowErrors[row.id];
		try {
			replaceRow(await table.swapTitleAuthor(row.id));
		} catch (e) {
			rowErrors[row.id] = e instanceof ApiError ? e.message : 'Could not reach the server.';
		} finally {
			swapping = null;
		}
	}

	// At the limit nothing more is picked, so the box is set to what really happened.
	function toggleRow(id: number, box: HTMLInputElement) {
		selected = selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id].slice(0, TABLE_BULK_MAX);
		box.checked = selected.includes(id);
	}

	function togglePage(box: HTMLInputElement) {
		const ids = rows.map((r) => r.id);
		selected = allOnPage ? selected.filter((id) => !ids.includes(id)) : [...new Set([...selected, ...ids])].slice(0, TABLE_BULK_MAX);
		box.checked = allOnPage;
	}

	// Said here: the panel is gone once everything is saved.
	let bulkDone = $state('');
	$effect(() => {
		if (selected.length) bulkDone = '';
	});

	function bulkApplied(result: TableBulkResult) {
		for (const row of result.rows) replaceRow(row);
		if (result.failed.length) return; // the panel stays, and says which
		selected = [];
		bulkOpen = false;
		bulkDone = `Updated ${result.ok.length} book${result.ok.length === 1 ? '' : 's'}.`;
	}

	async function toggleColumn(key: string) {
		const next = { ...visible, [key]: !visible[key] };
		if (key === 'title' && !next.title) return; // the row needs a name
		visible = next;
		settingsError = '';
		try {
			visible = (await table.saveSettings({ [key]: next[key] })).visible;
		} catch (e) {
			settingsError = e instanceof ApiError ? e.message : 'Column choice not saved.';
		}
	}

	function openCell(row: TableRow, spec: ColumnSpec) {
		if (spec.readonly || cells[cellKey(row, spec)]?.status === 'saving') return;
		editing = cellKey(row, spec);
	}
</script>

<svelte:head><title>Book table · Calibre-Web Automated</title></svelte:head>

{#snippet cell(row: TableRow, spec: ColumnSpec, prefix: string)}
	{@const key = cellKey(row, spec)}
	{@const state = cells[key]}
	{#if spec.readonly}
		{@const text = display(row, spec)}
		<span class="cell-btn block tabular-nums">{#if text}{text}{:else}<span class="ns-faint">—</span>{/if}</span>
	{:else if editing === key}
		<CellEditor {spec} value={spec.key === 'comments' ? row.comments : cellValue(row, spec.key)} id="{prefix}-{key}" onsave={(v) => save(row, spec, v)} oncancel={() => (editing = null)} />
	{:else}
		{@const text = display(row, spec)}
		<button
			type="button"
			class="cell-btn"
			class:is-saving={state?.status === 'saving'}
			class:is-saved={state?.status === 'saved'}
			class:is-error={state?.status === 'error'}
			title={state?.status === 'error' ? state.message : `Edit ${spec.label}`}
			aria-label="Edit {spec.label} of {row.title}"
			onclick={() => openCell(row, spec)}
		>
			{#if spec.kind === 'list' && Array.isArray(cellValue(row, spec.key)) && (cellValue(row, spec.key) as string[]).length}
				<span class="flex flex-wrap gap-1">
					{#each cellValue(row, spec.key) as string[] as v (v)}<span class="ns-chip !py-0 text-xs">{v}</span>{/each}
				</span>
			{:else if text}
				<span class={spec.key === 'title' ? 'font-medium' : ''}>{text}</span>
			{:else}
				<span class="ns-faint">—</span>
			{/if}
			{#if state?.status === 'saving'}<span class="ns-faint block text-[0.7rem]">Saving…</span>{/if}
			{#if state?.status === 'error'}<span class="block text-[0.7rem]" style:color="var(--ns-danger)">{state.message}</span>{/if}
		</button>
	{/if}
{/snippet}

<div class="ns -mx-4 -mb-6 min-h-[calc(100dvh-3.5rem)] px-4 pt-2 pb-8 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8">
	<header class="mb-5 flex flex-wrap items-end justify-between gap-4">
		<div class="min-w-0">
			<p class="ns-eyebrow">The ledger</p>
			<h1 class="ns-title mt-1 text-4xl sm:text-5xl">Book table</h1>
			{#if canEdit && !loadError}
				<p class="ns-muted mt-1 text-sm tabular-nums">
					{#if query}{total} of {totalUnfiltered} books match{:else}{totalUnfiltered} books{/if} · click a cell to edit it
				</p>
			{/if}
		</div>
	</header>

	{#if !canEdit}
		<div class="ns-shelf p-6">
			<p class="ns-title text-2xl">Editors only</p>
			<p class="ns-muted mt-2 text-sm">The book table edits metadata in place, so it needs the edit role. <a class="underline hover:text-[var(--ns-brass)]" href="{base}/">Back to the stacks</a></p>
		</div>
	{:else}
		<div class="mb-4 flex flex-wrap items-center gap-2">
			<input type="search" class="ns-input !w-full text-sm sm:!w-72" placeholder="Search titles, authors, tags…" bind:value={search} aria-label="Search the table" />
			<div class="relative">
				<button type="button" class="ns-btn text-sm" aria-expanded={pickerOpen} onclick={() => (pickerOpen = !pickerOpen)}>Columns</button>
				{#if pickerOpen}
					<div class="picker" role="group" aria-label="Visible columns">
						{#each specs as spec (spec.key)}
							<label class="flex min-h-8 items-center gap-2 text-sm">
								<input type="checkbox" checked={visible[spec.key]} disabled={spec.key === 'title'} onchange={() => toggleColumn(spec.key)} />
								{spec.label}
							</label>
						{/each}
						{#if settingsError}<p class="mt-1 text-xs" style:color="var(--ns-danger)">{settingsError}</p>{/if}
					</div>
				{/if}
			</div>
			<button type="button" class="ns-btn ns-btn-brass text-sm" disabled={!selected.length} onclick={() => (bulkOpen = true)}>
				Edit selected{selected.length ? ` (${selected.length})` : ''}
			</button>
			{#if selected.length}
				<button type="button" class="ns-btn text-sm" onclick={() => (fetching = true)}>Fetch metadata…</button>
				<button type="button" class="ns-btn text-sm" onclick={() => (selected = [])}>Clear selection</button>
			{/if}
			{#if bulkDone}<span class="text-sm" style:color="var(--ns-ok)" role="status">{bulkDone}</span>{/if}
			{#if loading && rows.length}<span class="ns-faint text-xs" role="status">Loading…</span>{/if}
		</div>

		{#if bulkOpen && selected.length}
			<BulkPanel {specs} {selected} onapplied={bulkApplied} onclose={() => (bulkOpen = false)} />
		{/if}

		{#if loadError}
			<div class="ns-shelf p-6" role="alert">
				<p class="ns-title text-2xl">The table could not be loaded</p>
				<p class="ns-muted mt-2 text-sm">{loadError}</p>
				<button type="button" class="ns-btn mt-4 text-sm" onclick={() => reloadTick++}>Try again</button>
			</div>
		{:else if loading && !rows.length}
			<div class="ns-shelf p-6"><p class="ns-muted text-sm" role="status">Taking the ledger off the shelf…</p></div>
		{:else if !rows.length}
			<div class="ns-shelf p-6">
				<p class="ns-title text-2xl">{query ? 'Nothing matches' : 'No books yet'}</p>
				<p class="ns-muted mt-2 text-sm">{query ? `No book matches “${query}”.` : 'Add books to the library and they appear here.'}</p>
			</div>
		{:else}
			<!-- Wide screens: one scrolling sheet with a sticky header. -->
			<div class="sheet hidden md:block" class:opacity-60={loading}>
				<table>
					<thead>
						<tr>
							<th class="w-10"><input type="checkbox" checked={allOnPage} onchange={(e) => togglePage(e.currentTarget)} aria-label="Select all on this page" /></th>
							{#each shown as spec (spec.key)}
								<th style:min-width="{spec.width}rem" aria-sort={spec.sort && sort === spec.sort ? (order === 'asc' ? 'ascending' : 'descending') : undefined}>
									{#if spec.sort}
										<button type="button" class="sort-btn" onclick={() => sortBy(spec)}>
											{spec.label}<span class="ns-faint" aria-hidden="true">{sort === spec.sort ? (order === 'asc' ? ' ▲' : ' ▼') : ''}</span>
										</button>
									{:else}{spec.label}{/if}
								</th>
							{/each}
							<th class="w-20"><span class="sr-only">Actions</span></th>
						</tr>
					</thead>
					<tbody>
						{#each rows as row (row.id)}
							<tr class:is-selected={selected.includes(row.id)}>
								<td class="relative">
									<span class="spine" style:background={spineColor(row.title)} aria-hidden="true"></span>
									<input type="checkbox" checked={selected.includes(row.id)} onchange={(e) => toggleRow(row.id, e.currentTarget)} aria-label="Select {row.title}" />
								</td>
								{#each shown as spec (spec.key)}
									<td>{@render cell(row, spec, 'w')}</td>
								{/each}
								<td>
									<div class="flex items-center gap-1">
										<a class="ns-btn !min-h-7 !px-2 text-xs" href="{base}/book/{row.id}" aria-label="Open {row.title}">Open</a>
										<button type="button" class="ns-btn !min-h-7 !px-2 text-xs" title="Swap title and author" aria-label="Swap title and author of {row.title}" disabled={swapping === row.id} onclick={() => swap(row)}>⇄</button>
									</div>
									{#if rowErrors[row.id]}<p class="mt-1 text-[0.7rem]" style:color="var(--ns-danger)">{rowErrors[row.id]}</p>{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>

			<!-- Phones: one card per book, fields stacked. -->
			<ul class="flex flex-col gap-3 md:hidden" class:opacity-60={loading}>
				{#each rows as row (row.id)}
					<li class="card" class:is-selected={selected.includes(row.id)} style:--spine={spineColor(row.title)}>
						<div class="mb-2 flex items-center gap-2">
							<input type="checkbox" checked={selected.includes(row.id)} onchange={(e) => toggleRow(row.id, e.currentTarget)} aria-label="Select {row.title}" />
							<a class="ns-eyebrow truncate hover:underline" href="{base}/book/{row.id}">Book #{row.id}</a>
							<button type="button" class="ns-btn ml-auto !min-h-8 !px-2.5 text-xs" disabled={swapping === row.id} onclick={() => swap(row)}>⇄ Swap title/author</button>
						</div>
						{#if rowErrors[row.id]}<p class="mb-2 text-xs" style:color="var(--ns-danger)">{rowErrors[row.id]}</p>{/if}
						<dl class="flex flex-col gap-1.5">
							{#each shown as spec (spec.key)}
								<div class="grid grid-cols-[6.5rem_1fr] items-start gap-2">
									<dt class="ns-label pt-1.5 !text-[0.7rem]">{spec.label}</dt>
									<dd class="min-w-0">{@render cell(row, spec, 'm')}</dd>
								</div>
							{/each}
						</dl>
					</li>
				{/each}
			</ul>

			<nav class="mt-5 flex flex-wrap items-center justify-between gap-3" aria-label="Pages">
				<button type="button" class="ns-btn text-sm" disabled={page <= 1 || loading} onclick={() => (page -= 1)}>← Previous</button>
				<span class="ns-muted text-sm tabular-nums">Page {page} of {pages}</span>
				<button type="button" class="ns-btn text-sm" disabled={page >= pages || loading} onclick={() => (page += 1)}>Next →</button>
			</nav>
		{/if}
	{/if}
</div>

<RefreshDialog bind:open={fetching} ids={selected} />

<style>
	.sheet {
		max-height: calc(100dvh - 15rem);
		overflow: auto;
		border: 1px solid var(--ns-line);
		border-radius: 0.75rem;
		background: var(--ns-ground-2);
		overscroll-behavior: contain;
	}
	table {
		width: max-content;
		min-width: 100%;
		border-collapse: separate;
		border-spacing: 0;
		font-size: 0.875rem;
	}
	thead th {
		position: sticky;
		top: 0;
		z-index: 2;
		background: var(--ns-ground-3);
		border-bottom: 3px solid var(--ns-wood-lip);
		padding: 0.55rem 0.6rem;
		text-align: left;
		font-size: 0.7rem;
		font-weight: 600;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--ns-ink-2);
		white-space: nowrap;
	}
	.sort-btn {
		text-transform: inherit;
		letter-spacing: inherit;
	}
	.sort-btn:hover {
		color: var(--ns-brass-2);
	}
	tbody td {
		border-bottom: 1px solid var(--ns-line);
		padding: 0.25rem 0.35rem;
		vertical-align: top;
		max-width: 22rem;
	}
	tbody tr:hover td {
		background: color-mix(in srgb, var(--ns-ground-3) 60%, transparent);
	}
	tr.is-selected td {
		background: color-mix(in srgb, var(--ns-brass) 9%, transparent);
	}
	tbody td:first-child {
		padding-left: 0.9rem;
		padding-top: 0.6rem;
	}
	.spine {
		position: absolute;
		left: 0;
		top: 0.3rem;
		bottom: 0.3rem;
		width: 0.3rem;
		border-radius: 1px;
	}
	.cell-btn {
		display: block;
		width: 100%;
		min-height: 2rem;
		padding: 0.3rem 0.35rem;
		border: 1px solid transparent;
		border-radius: 0.375rem;
		text-align: left;
		overflow-wrap: anywhere;
		transition: border-color 0.15s, background 0.15s;
	}
	.cell-btn:hover,
	.cell-btn:focus-visible {
		border-color: var(--ns-line);
		background: var(--ns-ground);
		outline: none;
	}
	.cell-btn:focus-visible {
		border-color: var(--ns-brass);
	}
	.cell-btn.is-saving {
		opacity: 0.6;
	}
	.cell-btn.is-saved {
		border-color: var(--ns-ok);
	}
	.cell-btn.is-error {
		border-color: var(--ns-danger);
	}
	.picker {
		position: absolute;
		z-index: 20;
		top: calc(100% + 0.35rem);
		left: 0;
		min-width: 13rem;
		max-height: 60dvh;
		overflow: auto;
		padding: 0.6rem 0.8rem;
		border: 1px solid var(--ns-line);
		border-radius: 0.6rem;
		background: var(--ns-ground-2);
		box-shadow: 0 12px 30px rgb(0 0 0 / 0.45);
	}
	.card {
		position: relative;
		padding: 0.8rem 0.8rem 0.9rem 1.15rem;
		border: 1px solid var(--ns-line);
		border-radius: 0.6rem;
		background: linear-gradient(180deg, var(--ns-ground-2), var(--ns-ground));
		border-bottom: 4px solid var(--ns-wood);
	}
	.card::before {
		content: '';
		position: absolute;
		left: 0.35rem;
		top: 0.6rem;
		bottom: 0.6rem;
		width: 0.3rem;
		border-radius: 1px;
		background: var(--spine);
	}
	.card.is-selected {
		border-color: var(--ns-brass);
	}
</style>
