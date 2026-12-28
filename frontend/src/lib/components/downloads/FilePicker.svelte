<script lang="ts">
	import { onMount } from 'svelte';
	import { ApiError, sources, type SourceFile, type SourceKind } from '$api';

	// Every file a source has for one book. Mounted while shown, because it loads by itself.
	let {
		source,
		book,
		chosen = $bindable('')
	}: { source: string; book: { item_id: string; title: string; authors: string[]; kind: SourceKind }; chosen?: string } = $props();

	let files = $state<SourceFile[] | null>(null);
	let error = $state('');

	onMount(() => {
		const { item_id, title, authors, kind } = book;
		const stop = new AbortController();
		sources
			.files(source, { item_id, title, authors, kind }, { signal: stop.signal })
			.then((r) => (files = r.items))
			.catch((e) => {
				if (!stop.signal.aborted) error = e instanceof ApiError ? e.message : 'Could not reach the server.';
			});
		return () => stop.abort();
	});
</script>

{#if error}
	<p class="text-sm text-danger" role="alert">{error}</p>
{:else if !files}
	<p class="text-sm text-muted" role="status">Looking for files. This can take a minute…</p>
{:else if !files.length}
	<p class="text-sm text-muted">The source has no files for this book.</p>
{:else}
	<div class="max-h-72 divide-y divide-line overflow-y-auto border-y border-line" role="radiogroup" aria-label="Files">
		{#each files as f (f.id)}
			<label class="flex cursor-pointer items-start gap-3 px-1 py-2.5 hover:bg-surface-2 has-checked:bg-surface-2">
				<input type="radio" name="file" class="mt-1 size-4 shrink-0 accent-accent" value={f.id} bind:group={chosen} />
				<span class="min-w-0">
					<span class="block text-sm break-words">{f.title || 'Unnamed file'}</span>
					<span class="flex flex-wrap gap-x-3 text-xs text-subtle tabular-nums">
						{#if f.authors.length}<span>{f.authors.join(', ')}</span>{/if}
						{#if f.format}<span class="uppercase">{f.format}</span>{/if}
						{#if f.size}<span>{f.size}</span>{/if}
						{#if f.language}<span>{f.language}</span>{/if}
						{#if f.availability !== null}<span>Availability {f.availability}</span>{/if}
					</span>
				</span>
			</label>
		{/each}
	</div>
{/if}
