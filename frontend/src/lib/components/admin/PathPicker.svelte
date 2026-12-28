<script lang="ts">
	import { ApiError } from '$api';
	import { adminHelpers, type PathListing } from '$lib/api/adminHelpers';

	// Browse the server's filesystem (GET /admin/pathchooser) and pick a folder or a file.
	// Open with `open = true`; onpick gets the chosen absolute path and the dialog closes.
	let {
		open = $bindable(false),
		title = 'Choose a path',
		start = '',
		folder = false,
		filter = '',
		onpick
	}: {
		open?: boolean;
		title?: string;
		/** Where to start browsing: the field's current value. */
		start?: string;
		/** Pick a folder (files are hidden) instead of a file. */
		folder?: boolean;
		/** Only show files with exactly this name, e.g. "ebook-convert". */
		filter?: string;
		onpick: (path: string) => void;
	} = $props();

	let dialog = $state<HTMLDialogElement>();
	let listing = $state<PathListing | null>(null);
	let loading = $state(false);
	let error = $state('');
	let jump = $state('');
	let selected = $state('');
	let controller: AbortController | null = null;

	async function load(path: string) {
		controller?.abort();
		const c = (controller = new AbortController());
		loading = true;
		error = '';
		const typed = jump;
		try {
			const l = await adminHelpers.listPath(path, { folder, filter, signal: c.signal });
			if (c.signal.aborted) return;
			listing = l;
			if (jump === typed) jump = l.cwd; // else a path is being typed: keep it
			selected = l.oldfile || '';
		} catch (e) {
			if (c.signal.aborted) return;
			error = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			if (controller === c) loading = false;
		}
	}

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			dialog.showModal();
			listing = null;
			load(start);
		} else if (!open && dialog.open) dialog.close();
	});

	function pick(path: string) {
		open = false;
		onpick(path);
	}

	const choice = $derived(folder ? (listing?.cwd ?? '') : selected);
</script>

<dialog
	bind:this={dialog}
	onclose={() => {
		open = false;
		controller?.abort();
	}}
	class="m-auto open:flex max-h-[min(40rem,calc(100dvh-2rem))] w-[min(36rem,calc(100vw-2rem))] flex-col rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
	aria-label={title}
>
	<header class="border-b border-line px-5 pt-4 pb-3">
		<h2 class="font-serif text-xl">{title}</h2>
		<p class="mt-0.5 text-xs text-subtle">
			{folder ? 'Open a folder, then choose it.' : filter ? `Pick the file named ${filter}.` : 'Pick a file.'} Paths are on the server.
		</p>
		<form
			class="mt-3 flex gap-2"
			onsubmit={(e) => {
				e.preventDefault();
				load(jump);
			}}
		>
			<input class="input min-w-0 flex-1 font-mono text-xs" bind:value={jump} aria-label="Path" spellcheck="false" autocomplete="off" />
			<button class="btn-outline shrink-0" type="submit" disabled={loading}>Go</button>
		</form>
	</header>

	<div class="min-h-40 flex-1 overflow-y-auto px-2 py-2" aria-busy={loading}>
		{#if error}
			<p role="alert" class="m-3 rounded-md border border-danger/60 bg-surface-2 px-3 py-2 text-sm text-danger">{error}</p>
		{:else if !listing}
			<p class="m-3 text-sm text-muted">Reading the folder…</p>
		{:else}
			{#if !listing.absolute}
				<p class="mx-3 mb-2 text-xs text-muted">That path doesn't exist on the server; showing CWA's working folder.</p>
			{/if}
			{#if listing.error}<p class="mx-3 mb-2 text-xs text-danger">{listing.error}</p>{/if}
			<ul class="text-sm {loading ? 'opacity-60' : ''}">
				{#if listing.parentdir}
					<li>
						<button class="flex w-full items-center gap-2 rounded px-3 py-1.5 text-left hover:bg-surface-2" onclick={() => load(listing!.parentdir)}>
							<span aria-hidden="true" class="w-4 text-accent">↰</span>
							<span class="text-muted">Up one level</span>
						</button>
					</li>
				{/if}
				{#each listing.files as f (f.fullpath)}
					<li>
						<button
							class="flex w-full min-w-0 items-center gap-2 rounded px-3 py-1.5 text-left hover:bg-surface-2 {selected === f.fullpath
								? 'bg-surface-2 outline outline-1 outline-accent'
								: ''}"
							onclick={() => (f.type === 'dir' ? load(f.fullpath) : (selected = f.fullpath))}
							ondblclick={() => f.type === 'file' && pick(f.fullpath)}
						>
							<span aria-hidden="true" class="w-4 shrink-0 {f.type === 'dir' ? 'text-accent' : 'text-subtle'}">{f.type === 'dir' ? '▸' : '·'}</span>
							<span class="min-w-0 flex-1 truncate">{f.name}{f.type === 'dir' ? '/' : ''}</span>
							{#if f.size}<span class="shrink-0 text-xs text-subtle">{f.size}</span>{/if}
						</button>
					</li>
				{:else}
					<li class="px-3 py-4 text-sm text-muted">
						{folder ? 'No sub-folders here.' : filter ? `No ${filter} here.` : 'This folder is empty.'}
					</li>
				{/each}
			</ul>
		{/if}
	</div>

	<footer class="flex flex-wrap items-center justify-end gap-2 border-t border-line px-5 py-3">
		<span class="mr-auto min-w-0 truncate font-mono text-xs text-subtle" title={choice}>{choice || 'Nothing selected'}</span>
		<button class="btn-ghost" onclick={() => (open = false)}>Cancel</button>
		<button class="btn-primary" disabled={!choice || loading} onclick={() => pick(choice)}>
			{folder ? 'Use this folder' : 'Use this file'}
		</button>
	</footer>
</dialog>
