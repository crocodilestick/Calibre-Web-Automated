<script lang="ts">
	// Settings > Libraries > Folders and files > Originals folder: a folder whose files are imported as copies and never changed.
	import { onMount } from 'svelte';
	import { originals, type OriginalFile, type Originals, type OriginalStatus, type OriginalsMode, type Paged } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import { formatBytes } from '$lib/format';
	import { Task } from '$lib/task.svelte';

	const PER_PAGE = 25;
	const POLL_MS = 5000;
	const LABELS: Record<OriginalStatus, string> = {
		imported: 'Imported',
		failed: 'Import failed',
		skipped: 'Left out',
		same: 'Same as another file',
		changed: 'Changed since import',
		again: 'Waiting to import again'
	};

	let info = $state<Originals | null>(null);
	let files = $state<Paged<OriginalFile> | null>(null);
	let status = $state<OriginalStatus | ''>('');
	let query = $state('');
	let page = $state(1);
	const load = new Task();
	const list = new Task();
	const act = new Task();

	const known = $derived(info ? Object.values(info.counts).reduce((a, b) => a + b, 0) : 0);
	const books = (n: number) => `${n.toLocaleString()} book${n === 1 ? '' : 's'}`;
	const summary = $derived.by(() => {
		if (!info) return '';
		if (info.mode === null) return 'Looking at the folder for the first time. This can take a minute.';
		if (info.mode === 'new_only') return 'Noting the books already there. New ones will be imported after that.';
		if (info.mode === 'paused') return 'Paused. Nothing is imported from this folder.';
		const busy = info.to_copy + info.importing;
		if (busy) return `Importing: ${books(busy)} to go.`;
		return 'Watching for new books.';
	});

	let latest = 0;
	async function loadFiles() {
		const mine = ++latest;
		const r = await list.run(() => originals.files({ status: status || undefined, q: query.trim() || undefined, page, per_page: PER_PAGE }));
		if (r && mine === latest) files = r;
	}
	async function refresh() {
		const before = known;
		const r = await load.run(() => originals.get());
		if (!r) return;
		info = r;
		if (!r.problem && (!files || known !== before)) await loadFiles();
	}
	onMount(() => {
		refresh();
		const timer = setInterval(() => {
			if (!document.hidden && info && !info.problem) refresh();
		}, POLL_MS);
		return () => clearInterval(timer);
	});

	function filter() {
		page = 1;
		loadFiles();
	}
	let typing: ReturnType<typeof setTimeout> | undefined;
	function search() {
		clearTimeout(typing);
		typing = setTimeout(filter, 250);
	}
	function turn(by: number) {
		page += by;
		loadFiles();
	}
	async function setMode(mode: Exclude<OriginalsMode, 'ask'>) {
		const r = await act.run(() => originals.setMode(mode));
		if (r) info = r;
	}
	async function setHardLinks(on: boolean) {
		if (!info) return;
		const before = info;
		info = { ...info, hard_links: on }; // so the switch goes back when CWA refuses
		info = (await act.run(() => originals.setHardLinks(on))) ?? before;
	}
	async function again(f: OriginalFile) {
		const r = await act.run(() => originals.importAgain(f.path), `${f.path} will be imported again.`);
		if (r) {
			info = r;
			loadFiles();
		}
	}
</script>

<Section title="Originals folder" description="Put books here to add them to the library and keep the files exactly as they are">
	{#snippet actions()}
		{#if info && !info.problem && info.mode === 'on'}
			<button type="button" class="btn-ghost" disabled={act.busy} onclick={() => setMode('paused')}>Pause</button>
		{:else if info && !info.problem && info.mode === 'paused'}
			<button type="button" class="btn-primary" disabled={act.busy} onclick={() => setMode('on')}>Resume</button>
		{/if}
	{/snippet}

	{#if act.error}<Notice kind="error">{act.error}</Notice>{/if}
	{#if act.done}<Notice kind="success">{act.done}</Notice>{/if}
	{#if load.error}<Notice kind="error">{load.error}</Notice>{/if}

	{#if !info}
		{#if load.busy}<p class="text-sm text-muted">Loading…</p>{/if}
	{:else if info.problem === 'missing'}
		<p class="text-sm text-muted">
			{#if info.built_in}
				Not in use: CWA couldn’t create <code class="break-all">{info.folder}</code>. Give the user CWA runs as (PUID and PGID) write access to the folder above it, or create it yourself.
			{:else}
				Not in use: <code class="break-all">{info.folder}</code> isn’t there. Check that the folder is mounted, then restart CWA.
			{/if}
		</p>
	{:else if info.problem === 'unreadable'}
		<Notice kind="error">CWA isn’t allowed to read <code class="break-all">{info.folder}</code>. Give the user CWA runs as (PUID and PGID) read access.</Notice>
	{:else if info.problem === 'overlaps'}
		<Notice kind="error">
			<code class="break-all">{info.folder}</code> shares files with <code class="break-all">{info.problem_folder}</code>, where CWA changes and deletes files. Use a separate folder.
		</Notice>
	{:else}
		{#if info.mode === 'ask'}
			<div class="mb-5 rounded-md border border-line bg-surface-2 p-4">
				<p class="text-sm">
					<code class="break-all">{info.folder}</code> already holds {info.found === null ? 'books' : books(info.found)}. Import them?
				</p>
				<p class="mt-1 text-xs text-subtle">If they are in your library already, choose new books only, or they may arrive a second time.</p>
				<div class="mt-3 flex flex-wrap gap-2">
					<button type="button" class="btn-primary" disabled={act.busy} onclick={() => setMode('new_only')}>New books only</button>
					<button type="button" class="btn-outline" disabled={act.busy} onclick={() => setMode('on')}>Import all of them</button>
				</div>
			</div>
		{:else}
			<p class="text-sm"><code class="break-all">{info.folder}</code></p>
			<p class="mt-1 text-sm text-muted" role="status">{summary}</p>
		{/if}
		<div class="mt-3 space-y-2 text-sm text-muted">
			<p>CWA imports a copy of each new book and never changes, moves or deletes the file. {info.shared ? 'The library keeps its own copy, or shares the disk space where it can.' : 'The library keeps its own copy, so each book takes up space twice.'}</p>
			<p>In the ingest folder, <code class="break-all">{info.ingest_folder}</code>, it’s the other way round: CWA removes each file once it’s imported.</p>
			{#if info.built_in}
				<p>To use a folder you already have, mount it at <code class="break-all">{info.mount}</code> and restart CWA. Read-only works. Books already in it wait for your answer here.</p>
			{/if}
		</div>
		<div class="mt-4">
			<Toggle
				bind:checked={() => info?.hard_links ?? false, setHardLinks}
				disabled={act.busy}
				label="Hard link PDFs, comics and audiobooks"
				hint="One file in both folders, so it takes up space once. Whatever changes it in the library then changes your original too: CWA never does, but Calibre’s “Embed metadata” would."
			/>
			{#if info.shared}
				<p class="mt-1 text-xs text-subtle">{books(info.shared)} so far {info.shared === 1 ? 'shares its' : 'share their'} disk space with the original: {formatBytes(info.shared_bytes)} saved.</p>
			{/if}
		</div>
		{#if info.blocked === 'no_space'}
			<div class="mt-3"><Notice kind="error">There isn’t enough free space to copy the next book. CWA tries again every minute.</Notice></div>
		{/if}
		{#if info.unreadable}
			<p class="mt-2 text-xs text-danger">{info.unreadable.toLocaleString()} {info.unreadable === 1 ? 'file or folder' : 'files or folders'} couldn’t be read. The log names files that failed to copy.</p>
		{/if}

		{#if known}
			<div class="mt-5 flex flex-wrap gap-2">
				<select class="input w-auto" aria-label="Show" bind:value={status} onchange={filter}>
					<option value="">All files ({known.toLocaleString()})</option>
					{#each Object.entries(LABELS) as [value, label] (value)}
						{@const n = info.counts[value as OriginalStatus]}
						{#if n || status === value}<option {value}>{label} ({n.toLocaleString()})</option>{/if}
					{/each}
				</select>
				<input class="input w-full max-w-xs" type="search" placeholder="Find a file" aria-label="Find a file in the originals folder" bind:value={query} oninput={search} />
			</div>
			{#if list.error}<div class="mt-3"><Notice kind="error">{list.error}</Notice></div>{/if}
			{#if files}
				<ul class="mt-3 divide-y divide-line">
					{#each files.items as f (f.path)}
						<li class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2">
							<div class="min-w-0 flex-1 basis-40">
								<p class="text-sm break-words">{f.path}</p>
								<p class="text-xs {f.status === 'failed' ? 'text-danger' : 'text-subtle'}">{LABELS[f.status]}</p>
							</div>
							{#if f.status !== 'again'}
								<button type="button" class="btn-ghost shrink-0" disabled={act.busy || info.mode !== 'on'}
									aria-label="Import {f.path} again" onclick={() => again(f)}>{f.status === 'skipped' ? 'Import' : 'Import again'}</button>
							{/if}
						</li>
					{:else}
						<li class="py-2 text-sm text-muted">No files match.</li>
					{/each}
				</ul>
				{#if files.pages > 1}
					<div class="mt-3 flex items-center justify-between gap-3 text-sm text-muted">
						<button type="button" class="btn-ghost" disabled={page <= 1 || list.busy} onclick={() => turn(-1)}>Previous</button>
						<span>Page {files.page} of {files.pages}</span>
						<button type="button" class="btn-ghost" disabled={page >= files.pages || list.busy} onclick={() => turn(1)}>Next</button>
					</div>
				{/if}
			{/if}
		{/if}
	{/if}
</Section>
