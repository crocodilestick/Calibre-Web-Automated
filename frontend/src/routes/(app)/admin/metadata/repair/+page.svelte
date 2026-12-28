<script lang="ts">
	// Books that hold another book's metadata, found by comparing each with its own file
	// (cps/services/metadata_repair.py). Check what changes, then repair the ticked ones.
	import { onDestroy } from 'svelte';
	import { base } from '$app/paths';
	import { metadataRepair, type RepairItem, type RepairReason, type RepairValue } from '$lib/api/admin';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Cover from '$lib/components/Cover.svelte';
	import MetadataGaps from '$lib/components/admin/MetadataGaps.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { FIELD_LABELS } from '$lib/components/admin/review/labels';
	import { changeText } from '$lib/fetched-metadata';
	import type { FetchedField, FetchedValue } from '$lib/api/metadata';
	import { Task } from '$lib/task.svelte';

	const REASONS: Record<RepairReason, string> = {
		author: 'Different author',
		folder: 'Filed under another author',
		original: 'Imported with another author',
		title: 'Different title',
		match: 'Matched to another book'
	};
	const BATCH = 10;

	let items = $state<RepairItem[]>([]);
	let selected = $state(new Set<number>());
	let newCover = $state(new Set<number>());
	let checked = $state(0);
	let total = $state(0);
	let unreadable = $state(0);
	let removesDuplicates = $state(false);
	let scanning = $state(false);
	let scanned = $state(false);
	let kept = $state(0);
	let justKept = $state<RepairItem[]>([]);
	let lookup = $state(true);
	let confirming = $state(false);
	let progress = $state<{ at: number; of: number } | null>(null);
	let done = $state('');
	let failures = $state<string[]>([]);
	let gone = false;
	const scan = new Task();
	const repair = new Task();
	const keeping = new Task();

	const books = (n: number) => `${n.toLocaleString()} ${n === 1 ? 'book' : 'books'}`;
	const allSelected = $derived(items.length > 0 && items.every((i) => selected.has(i.book_id)));

	async function look() {
		items = [];
		selected = new Set();
		newCover = new Set();
		justKept = [];
		checked = unreadable = kept = 0;
		scanning = scanned = true;
		let next: number | null = 0;
		while (next !== null && !gone) {
			const from: number = next;
			const part = await scan.run(() => metadataRepair.scan(from));
			if (!part) break;
			items = [...items, ...part.items];
			checked += part.checked;
			unreadable += part.unreadable;
			kept += part.kept;
			total = part.total;
			removesDuplicates = part.removes_duplicates;
			next = part.next;
		}
		scanning = false;
	}
	onDestroy(() => (gone = true));

	function select(id: number, on: boolean) {
		const next = new Set(selected);
		if (on) next.add(id);
		else next.delete(id);
		selected = next;
	}

	/** Asking for a cover means repairing the book. */
	function wantCover(id: number, on: boolean) {
		const next = new Set(newCover);
		if (on) next.add(id);
		else next.delete(id);
		newCover = next;
		if (on) select(id, true);
	}

	// Kept books stay named here for an undo until the next check.
	async function keep(item: RepairItem) {
		if (!(await keeping.run(() => metadataRepair.keep(item.book_id)))) return;
		items = items.filter((i) => i.book_id !== item.book_id);
		select(item.book_id, false);
		justKept = [...justKept, item];
		kept += 1;
	}
	async function unkeep(item: RepairItem) {
		if (!(await keeping.run(() => metadataRepair.unkeep(item.book_id)))) return;
		justKept = justKept.filter((i) => i.book_id !== item.book_id);
		items = [...items, item].sort((a, b) => a.book_id - b.book_id);
		kept -= 1;
	}
	async function listAll() {
		if (await keeping.run(() => metadataRepair.unkeep())) look();
	}

	async function run() {
		const ids = items.filter((i) => selected.has(i.book_id)).map((i) => i.book_id);
		const titles = new Map(items.map((i) => [i.book_id, i.title]));
		let repaired = 0;
		let lookingUp = false;
		done = '';
		failures = [];
		for (let at = 0; at < ids.length && !gone; at += BATCH) {
			progress = { at, of: ids.length };
			const r = await repair.run(() => {
				const batch = ids.slice(at, at + BATCH);
				return metadataRepair.run(batch, lookup, lookup ? batch.filter((id) => newCover.has(id)) : []);
			});
			if (!r) break;
			repaired += r.done.length;
			lookingUp ||= r.looking_up;
			failures = [...failures, ...r.failed.map((f) => `${titles.get(f.id) ?? f.id}: ${f.message}`)];
			const finished = new Set(r.done);
			items = items.filter((i) => !finished.has(i.book_id));
			selected = new Set([...selected].filter((id) => !finished.has(id)));
		}
		progress = null;
		if (repaired) {
			done = `Repaired ${books(repaired)}.${lookingUp ? ' Looking up what is missing in the background.' : lookup ? ' What is missing is looked up once the background worker runs.' : ''} You can undo it on a book’s page.`;
		}
	}

	function text(field: string, now: RepairValue, after: RepairValue) {
		const t = changeText({ field: field as FetchedField, old: now as FetchedValue, new: after as FetchedValue });
		return (after === null || after === '') && lookup ? { ...t, now: 'Emptied, then looked up' } : t;
	}
</script>

<svelte:head><title>Repair metadata · Admin</title></svelte:head>

<Section title="Books with the wrong metadata" description="Find books that ended up with another book’s title, author or series, for example after a wrong match, and put the right details back.">
	{#snippet actions()}
		<button type="button" class={scanned ? 'btn-outline' : 'btn-primary'} disabled={scanning || !!progress} onclick={look}>{scanning ? 'Checking…' : scanned ? 'Check again' : 'Check your library'}</button>
	{/snippet}
	{#if scan.error}<Notice kind="error">{scan.error}</Notice>{/if}
	{#if keeping.error}<Notice kind="error">{keeping.error}</Notice>{/if}
	{#if repair.error}<Notice kind="error">{repair.error}</Notice>{/if}
	{#if done}<Notice kind="success">{done}</Notice>{/if}
	{#if failures.length}
		<Notice kind="error">{#each failures as f, i (i)}<span class="block">{f}</span>{/each}</Notice>
	{/if}
	<p class="text-sm text-muted" role="status">
		{#if !scanned}
			Compares each book with its own file, its folder name and the backup from its import. Nothing changes until you press Repair.
		{:else if scanning}
			Checking… {checked.toLocaleString()}{total ? ` of ${books(total)}` : ''}
		{:else if !scan.error}
			{books(checked)} checked, {items.length ? `${items.length.toLocaleString()} to look at` : 'nothing left to repair'}.
		{/if}
		{#if unreadable}{books(unreadable)} skipped: no EPUB that can be read.{/if}
	</p>
	{#if justKept.length}
		<div class="mt-3 flex flex-wrap items-center gap-2 text-sm">
			<span class="text-subtle">Kept as they are:</span>
			{#each justKept as k (k.book_id)}
				<span class="chip">{k.title}
					<button type="button" class="ml-1 underline" aria-label="Undo for {k.title}" disabled={keeping.busy} onclick={() => unkeep(k)}>Undo</button>
				</span>
			{/each}
		</div>
	{/if}
	{#if scanned && !scanning && kept > justKept.length}
		<p class="mt-2 text-sm text-muted">{books(kept)} left out because you marked {kept === 1 ? 'it' : 'them'} as correct. <button type="button" class="text-accent hover:underline" disabled={keeping.busy || !!progress} onclick={listAll}>List {kept === 1 ? 'it' : 'them'} again</button></p>
	{/if}
	<p class="mt-1 text-xs text-subtle">Tags and ratings stay as they are, and so do covers unless you ask for a new one. Details the file doesn’t have are emptied if they came from the other book.</p>
</Section>

{#if items.length}
	<div class="sticky top-16 z-10 mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md bg-surface-2 px-3.5 py-2" role="group" aria-label="Selected books">
		<label class="flex min-h-9 cursor-pointer items-center gap-3 text-sm">
			<input type="checkbox" class="size-4 accent-[var(--color-accent)]" checked={allSelected} disabled={!!progress}
				onchange={(e) => (selected = e.currentTarget.checked ? new Set(items.map((i) => i.book_id)) : new Set())} />
			{selected.size ? `${selected.size} selected` : 'Select all'}
		</label>
		<label class="flex min-h-9 cursor-pointer items-center gap-2 text-sm">
			<input type="checkbox" class="size-4 accent-[var(--color-accent)]" bind:checked={lookup} disabled={!!progress} />
			Then look up what’s missing
		</label>
		<button type="button" class="btn-primary ml-auto" disabled={!selected.size || scanning || !!progress} onclick={() => (confirming = true)}>
			{progress ? `Repairing ${progress.at} of ${progress.of}…` : 'Repair'}
		</button>
	</div>
	<ul class="mb-8 space-y-3">
		{#each items as item (item.book_id)}
			<li class="flex gap-3 rounded-md border border-line px-3.5 py-3">
				<input type="checkbox" class="mt-1 size-4 shrink-0 accent-[var(--color-accent)]" aria-label="Select {item.title}" disabled={!!progress}
					checked={selected.has(item.book_id)} onchange={(e) => select(item.book_id, e.currentTarget.checked)} />
				<div class="w-14 shrink-0 sm:w-20"><Cover src={item.cover_url} alt="Current cover of {item.title}" title={item.title} author={item.authors[0] ?? ''} seed={item.book_id} /></div>
				<div class="min-w-0 flex-1">
					<p class="break-words"><a class="font-medium hover:text-accent" href="{base}/book/{item.book_id}">{item.title}</a> <span class="text-sm text-muted">{item.authors.join(', ')}</span></p>
					<p class="mt-0.5 text-xs text-accent">{item.reasons.map((r) => REASONS[r]).join(' · ')}</p>
					<dl class="mt-2 grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-sm sm:grid-cols-[7rem_minmax(0,1fr)]">
						{#each item.changes as c (c.field)}
							{@const t = text(c.field, c.now, c.after)}
							<dt class="text-subtle">{FIELD_LABELS[c.field] ?? c.field}</dt>
							<dd class="min-w-0">
								<span class="line-clamp-2 break-words">{t.now}</span>
								{#if t.before}<span class="line-clamp-2 break-words text-subtle">Was: {t.before}</span>{/if}
							</dd>
						{/each}
					</dl>
					<div class="mt-2 flex flex-wrap items-center gap-x-5">
						<label class="flex min-h-9 items-center gap-2 text-sm {lookup ? 'cursor-pointer' : 'opacity-50'}" title={lookup ? undefined : 'Needs “Then look up what’s missing”'}>
							<input type="checkbox" class="size-4 accent-[var(--color-accent)]" aria-label="Get a new cover for {item.title}" disabled={!lookup || !!progress}
								checked={lookup && newCover.has(item.book_id)} onchange={(e) => wantCover(item.book_id, e.currentTarget.checked)} />
							Get a new cover
						</label>
						<button type="button" class="min-h-9 text-sm text-accent hover:underline disabled:opacity-50" aria-label="{item.title} is correct, keep it" disabled={keeping.busy || !!progress} onclick={() => keep(item)}>It’s correct, keep it</button>
					</div>
				</div>
			</li>
		{/each}
	</ul>
{/if}

<MetadataGaps />

<ConfirmDialog bind:open={confirming} title="Repair {books(selected.size)}?" confirmLabel="Repair" onconfirm={run}>
	The values shown are saved to your library{lookup ? ', then missing details such as the series are looked up' : ''}. You can undo it on each book’s page.
	{#if removesDuplicates}<span class="mt-2 block">Automatic duplicate removal is on. With its real title and author back, a book you already have can be removed as a duplicate. <a class="text-accent hover:underline" href="{base}/admin/duplicates/settings">Duplicate settings</a></span>{/if}
</ConfirmDialog>
