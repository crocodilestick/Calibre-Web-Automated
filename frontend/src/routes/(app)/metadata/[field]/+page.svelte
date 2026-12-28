<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { metadataManager, type ManagedPreview, type ManagedResult, type ManagedValue, type RuleLine } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import ForNewBooks from '$lib/components/metadata/ForNewBooks.svelte';
	import ManagerDialog from '$lib/components/metadata/ManagerDialog.svelte';
	import MergeValuesDialog from '$lib/components/metadata/MergeValuesDialog.svelte';
	import RuleDialog from '$lib/components/metadata/RuleDialog.svelte';
	import RulePicker from '$lib/components/metadata/RulePicker.svelte';
	import UsedByNote from '$lib/components/metadata/UsedByNote.svelte';
	import { FIELD_INFO, count, fold, nameList } from '$lib/components/metadata/fields';
	import { notice, say, sayError } from '$lib/components/metadata/notice.svelte';

	let { data } = $props();
	const field = $derived(data.field);
	const info = $derived(FIELD_INFO[field]);
	const values = $derived(data.list.values);

	type Sort = 'name' | 'most' | 'fewest';
	let filter = $state('');
	let sort = $state<Sort>('name');
	let unusedOnly = $state(false);
	let selected = $state<Set<number>>(new Set());
	let anchor = $state<number | null>(null);
	let allGroups = $state(false);
	// A new field starts clean.
	$effect(() => {
		void field;
		filter = '';
		unusedOnly = false;
		selected = new Set();
		anchor = null;
		allGroups = false;
	});

	// Drop picks that a merge or delete removed.
	$effect(() => {
		const ids = new Set(values.map((v) => v.id));
		if ([...selected].some((id) => !ids.has(id))) selected = new Set([...selected].filter((id) => ids.has(id)));
	});

	// The bar for picked values takes the place of the last notice; History still has its Undo.
	$effect(() => {
		if (selected.size && notice.now?.tone === 'ok') notice.now = null;
	});

	const query = $derived(fold(filter.trim()));
	const shown = $derived.by(() => {
		let list = values;
		if (query) list = list.filter((v) => fold(v.name).includes(query) || (v.code ?? '').includes(query));
		if (unusedOnly) list = list.filter((v) => !v.count);
		if (sort === 'most') list = [...list].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
		if (sort === 'fewest') list = [...list].sort((a, b) => a.count - b.count || a.name.localeCompare(b.name));
		return list;
	});
	const maxCount = $derived(Math.max(1, ...values.map((v) => v.count)));
	const picked = $derived(values.filter((v) => selected.has(v.id)));
	const pickedBooks = $derived(picked.reduce((n, v) => n + v.count, 0));
	const groups = $derived(data.groups);
	const visibleGroups = $derived(allGroups ? groups : groups.slice(0, 6));
	const allShownPicked = $derived(shown.length > 0 && shown.every((v) => selected.has(v.id)));

	// No preventDefault on a checkbox's click: the browser would put the old tick back after this ran.
	function toggle(value: ManagedValue, e: MouseEvent | KeyboardEvent) {
		const next = new Set(selected);
		const index = shown.findIndex((v) => v.id === value.id);
		if (e.shiftKey && anchor !== null) {
			const from = shown.findIndex((v) => v.id === anchor);
			if (from >= 0) {
				const on = !selected.has(value.id);
				const [a, b] = from < index ? [from, index] : [index, from];
				for (const v of shown.slice(a, b + 1)) on ? next.add(v.id) : next.delete(v.id);
				selected = next;
				anchor = value.id;
				return;
			}
		}
		next.has(value.id) ? next.delete(value.id) : next.add(value.id);
		selected = next;
		anchor = value.id;
	}

	function toggleAll() {
		const next = new Set(selected);
		if (allShownPicked) for (const v of shown) next.delete(v.id);
		else for (const v of shown) next.add(v.id);
		selected = next;
	}

	// --- merge / rename -------------------------------------------------------------
	let mergeOpen = $state(false);
	let mergeSources = $state<ManagedValue[]>([]);
	let mergeInitial = $state<string[]>([]);

	function openMerge(sources: ManagedValue[], initial: string[] = []) {
		mergeSources = sources;
		mergeInitial = initial;
		mergeOpen = true;
	}

	function name(v: { name: string }) {
		return `“${v.name}”`;
	}

	async function done(result: ManagedResult) {
		const into = (result.targets ?? []).map((t) => (field === 'languages' ? (values.find((v) => v.code === t.name)?.name ?? t.name) : t.name));
		const books = count(result.books_changed, 'book');
		const undo = { field, change: result.change };
		selected = new Set();
		if (result.renamed && !result.removed.length) {
			say(`Renamed “${result.renamed.from}” to “${result.renamed.to}” on ${books}.`, undo);
		} else if (result.removed.length) {
			const gone = result.removed.length + (result.renamed ? 1 : 0);
			say(`Merged ${count(gone, info.singular, info.plural)} into ${nameList(into)} on ${books}.`, undo);
		} else {
			say('Nothing to change: that is already the name.');
		}
		await invalidate('app:metadata');
	}

	// --- into a rule for new books ------------------------------------------------------
	let pickerOpen = $state(false);
	let ruleOpen = $state(false);
	let rule = $state<{ sources: string[]; targets: string[]; adding: string[]; editing: boolean }>({ sources: [], targets: [], adding: [], editing: false });
	const pickedNames = $derived(picked.map((v) => v.code ?? v.name));
	const languageNames = $derived(Object.fromEntries(values.flatMap((v) => (v.code ? [[v.code, v.name]] : []))));

	/** Without a line: a rule of their own. */
	function openRule(line?: RuleLine) {
		rule = { sources: line?.sources.map((s) => s.source) ?? [], targets: line?.target_names ?? [], adding: pickedNames, editing: !!line };
		ruleOpen = true;
	}

	async function ruleSaved(books: number, change: number | null) {
		selected = new Set();
		say(books ? `Rule saved, and ${count(books, 'book')} changed.` : 'Rule saved.', { field, change });
		await invalidate('app:metadata');
	}

	// --- delete -----------------------------------------------------------------------
	let deleteOpen = $state(false);
	let deleting = $state<ManagedValue[]>([]);
	let deletePreview = $state<ManagedPreview | null>(null);
	let dropNew = $state(false);
	let busy = $state(false);
	// The summed counts stand in until the preview is there.
	const deleteBooks = $derived(deletePreview?.books ?? deleting.reduce((n, v) => n + v.count, 0));

	async function askDelete(list: ManagedValue[]) {
		deleting = list;
		deletePreview = null;
		// Clearing out unused leftovers says nothing about new books; taking a value off books does.
		dropNew = list.every((v) => v.count > 0);
		deleteOpen = true;
		const preview = await metadataManager.preview(field, list.map((v) => v.id)).catch(() => null);
		if (deleting === list) deletePreview = preview;
	}

	async function runDelete() {
		if (busy) return;
		busy = true;
		try {
			const result = await metadataManager.remove(field, deleting.map((v) => v.id), dropNew);
			const what = count(result.removed.length, info.singular, info.plural);
			selected = new Set();
			say(
				result.books_changed ? `Deleted ${what}, taken off ${count(result.books_changed, 'book')}.` : `Deleted ${what}.`,
				{ field, change: result.change }
			);
			await invalidate('app:metadata');
		} catch (e) {
			sayError(e);
		} finally {
			busy = false;
			deleteOpen = false;
		}
	}

	const unused = $derived(values.filter((v) => !v.count));
	const browseHref = (v: ManagedValue) => `${base}/browse/${info.browse}/${v.id}`;
	// Bars on a square-root scale, so one huge tag doesn't flatten the rest.
	const bar = (n: number) => `${Math.max(n ? 4 : 0, Math.round((Math.sqrt(n) / Math.sqrt(maxCount)) * 100))}%`;
</script>

<p class="mb-5 max-w-2xl text-sm text-muted">{info.hint}</p>

{#if groups.length}
	<section class="mb-8" aria-labelledby="mm-alike">
		<div class="mb-3 flex items-baseline gap-3">
			<h2 id="mm-alike" class="font-serif text-2xl">Look-alikes</h2>
			<span class="text-xs text-subtle">{count(groups.length, 'group')} that differ only in case, spacing, punctuation, word order or a plural</span>
		</div>
		<ul class="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3">
			{#each visibleGroups as group (group.map((v) => v.id).join('-'))}
				<li class="flex flex-col gap-3 rounded-card border border-line bg-surface p-4">
					<ul class="flex flex-wrap gap-1.5">
						{#each group as v, i (v.id)}
							<li class="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-sm {i === 0 ? 'border-accent/60 text-accent' : 'border-line text-fg'}">
								<span class="font-medium">{v.name}</span><span class="text-xs text-subtle tabular-nums">{v.count}</span>
							</li>
						{/each}
					</ul>
					<div class="mt-auto flex flex-wrap gap-2">
						<button class="btn-brass min-h-9 max-w-full truncate py-1.5" onclick={() => openMerge(group, [group[0].name])}>
							Merge into {name(group[0])}
						</button>
						<button class="btn-ghost min-h-9 py-1.5" onclick={() => openMerge(group)}>Other name…</button>
					</div>
				</li>
			{/each}
		</ul>
		{#if groups.length > visibleGroups.length}
			<button class="btn-ghost mt-2" onclick={() => (allGroups = true)}>Show all {groups.length}</button>
		{/if}
	</section>
{/if}

<section aria-labelledby="mm-all">
	<div class="mb-3 flex flex-wrap items-center gap-x-4 gap-y-3">
		<h2 id="mm-all" class="font-serif text-2xl">
			All {info.plural} <span class="text-base text-subtle tabular-nums">{values.length.toLocaleString()}</span>
		</h2>
		<label class="relative ml-auto block w-full sm:w-64">
			<span class="sr-only">Filter {info.plural}</span>
			<Icon name="search" size={16} class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle" />
			<input class="input pl-9" type="search" placeholder="Filter {info.plural}" autocomplete="off" spellcheck="false" bind:value={filter} />
		</label>
		<label class="flex items-center gap-2 text-sm text-muted">
			<span class="sr-only sm:not-sr-only">Sort</span>
			<select class="input w-auto py-1.5 pr-8" bind:value={sort}>
				<option value="name">A to Z</option>
				<option value="most">Most books</option>
				<option value="fewest">Fewest books</option>
			</select>
		</label>
		{#if unused.length}
			<button
				class="chip min-h-9 px-3 text-sm {unusedOnly ? 'border-accent bg-accent/10 text-accent' : ''}"
				aria-pressed={unusedOnly}
				onclick={() => (unusedOnly = !unusedOnly)}
			>
				Unused <span class="ml-1.5 text-xs text-subtle tabular-nums">{unused.length}</span>
			</button>
		{/if}
	</div>

	{#if !values.length}
		<p class="rounded-xl border border-dashed border-line px-6 py-16 text-center font-serif text-xl text-muted italic">No {info.plural} in the library yet.</p>
	{:else if !shown.length}
		<p class="rounded-xl border border-dashed border-line px-6 py-16 text-center font-serif text-xl text-muted italic">Nothing matches “{filter.trim()}”.</p>
	{:else}
		<div class="overflow-hidden rounded-card border border-line bg-surface">
			<div class="flex min-h-11 items-center gap-3 border-b border-line bg-surface-2/60 px-4 text-xs text-subtle">
				<input type="checkbox" class="size-4 accent-[var(--color-accent)]" checked={allShownPicked} onchange={toggleAll} aria-label="Select all shown" />
				<span class="eyebrow">{info.singular}</span>
				<span class="eyebrow ml-auto">Books</span>
				<span class="w-[4.5rem]" aria-hidden="true"></span>
			</div>
			<ul class="divide-y divide-line/70">
				{#each shown as v (v.id)}
					{@const on = selected.has(v.id)}
					<li class="group flex min-h-12 items-center gap-3 px-4 transition-colors {on ? 'bg-accent/10' : 'hover:bg-surface-2/50'}">
						<input
							type="checkbox"
							class="size-4 shrink-0 accent-[var(--color-accent)]"
							checked={on}
							onclick={(e) => toggle(v, e)}
							aria-label="Select {v.name}"
						/>
						<button type="button" class="min-w-0 flex-1 truncate py-2 text-left font-serif text-lg {on ? 'text-accent' : ''}" onclick={(e) => toggle(v, e)} title={v.name}>
							{v.name}{#if v.code}<span class="ml-2 font-sans text-xs text-subtle uppercase">{v.code}</span>{/if}
						</button>
						<span class="hidden w-40 sm:block" aria-hidden="true">
							<span class="block h-1.5 rounded-full bg-surface-3"><span class="block h-full rounded-full bg-accent/70" style="width:{bar(v.count)}"></span></span>
						</span>
						<span class="w-12 text-right text-sm tabular-nums {v.count ? '' : 'text-subtle italic'}">{v.count ? v.count.toLocaleString() : 'none'}</span>
						<span class="flex w-[4.5rem] justify-end gap-0.5">
							<button
								type="button"
								class="grid size-8 place-items-center rounded-md text-subtle hover:bg-surface-2 hover:text-accent"
								title="Rename or merge"
								aria-label="Rename {v.name}"
								onclick={() => openMerge([v])}><Icon name="pencil" size={15} /></button
							>
							{#if v.count}
								<a
									href={browseHref(v)}
									class="grid size-8 place-items-center rounded-md text-subtle hover:bg-surface-2 hover:text-accent"
									title="Show its books"
									aria-label="Books with {v.name}"><Icon name="chevron_right" size={16} /></a
								>
							{:else}
								<button
									type="button"
									class="grid size-8 place-items-center rounded-md text-subtle hover:bg-surface-2 hover:text-danger"
									title="Delete"
									aria-label="Delete {v.name}"
									onclick={() => askDelete([v])}><Icon name="x" size={15} /></button
								>
							{/if}
						</span>
					</li>
				{/each}
			</ul>
		</div>
		<p class="mt-2 text-xs text-subtle [@media(hover:none)]:hidden">Shift-click picks a run of values.</p>
	{/if}
</section>

{#if picked.length}
	<!-- Brass bar along the bottom while values are picked. -->
	<div class="sticky bottom-4 z-30 mt-6 flex flex-wrap items-center gap-3 rounded-card border border-accent/50 bg-surface/95 px-4 py-3 shadow-card backdrop-blur-sm" role="region" aria-label="Selection">
		<span class="text-sm">
			<strong class="font-bold text-accent tabular-nums">{picked.length}</strong>
			{picked.length === 1 ? info.singular : info.plural} picked
			<span class="text-subtle">· {count(pickedBooks, 'book link', 'book links')}</span>
		</span>
		<div class="ml-auto flex flex-wrap justify-end gap-2">
			<button class="btn-ghost" onclick={() => (selected = new Set())}>Clear</button>
			<button class="btn-outline border-danger/60 text-danger" onclick={() => askDelete(picked)}>Delete</button>
			<button class="btn-outline" onclick={() => (pickerOpen = true)}>Add to a rule…</button>
			{#if picked.length === 1}
				<button class="btn-primary" onclick={() => openMerge(picked)}>Rename…</button>
			{:else}
				<button class="btn-primary" onclick={() => openMerge(picked)}>Merge into…</button>
			{/if}
		</div>
	</div>
{/if}

<MergeValuesDialog
	bind:open={mergeOpen}
	{field}
	sources={mergeSources}
	{values}
	multi={data.list.multi_target}
	initial={mergeInitial}
	ondone={done}
/>

<RulePicker bind:open={pickerOpen} {field} names={pickedNames} onpick={openRule} />
<RuleDialog bind:open={ruleOpen} {field} multi={data.list.multi_target} names={languageNames} {...rule} ondone={ruleSaved} />

<ManagerDialog bind:open={deleteOpen} eyebrow="Delete" title="Delete {count(deleting.length, info.singular, info.plural)}?" onsubmit={runDelete}>
	<div class="space-y-3 text-sm text-muted">
		<p class="[overflow-wrap:anywhere]">{nameList(deleting.map((v) => v.name))}</p>
		{#if deleteBooks}
			<p>Taken off <strong class="text-fg">{count(deleteBooks, 'book')}</strong>. The books stay, and you can undo this under History.</p>
		{:else}
			<p>No book uses {deleting.length === 1 ? 'it' : 'them'}.</p>
		{/if}
		{#if deletePreview}<UsedByNote used={deletePreview.used_by} moves={false} />{/if}
		<ForNewBooks bind:checked={dropNew} hint={`New books come in without ${nameList(deleting.map((v) => v.name), 3)}.`} />
	</div>
	{#snippet footer()}
		<button type="button" class="btn-ghost" disabled={busy} onclick={() => (deleteOpen = false)}>Cancel</button>
		<button type="submit" class="btn-outline border-danger text-danger" disabled={busy}>{busy ? 'Deleting…' : 'Delete'}</button>
	{/snippet}
</ManagerDialog>
