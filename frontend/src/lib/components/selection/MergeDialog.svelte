<script lang="ts">
	import { goto, invalidateAll } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, merge, type BookListItem, type MergePreview } from '$api';
	import Icon from '$lib/components/Icon.svelte';

	// Merge the selected books into one (classic books table "Merge"): pick the book to
	// keep, read what it will gain and what gets deleted, then confirm.
	let {
		open = $bindable(false),
		ids,
		ondone
	}: { open?: boolean; ids: number[]; ondone?: () => void } = $props();

	let dialog = $state<HTMLDialogElement>();
	let targetId = $state<number | null>(null);
	let books = $state<BookListItem[]>([]);
	let preview = $state<MergePreview | null>(null);
	let loading = $state(false);
	let merging = $state(false);
	let error = $state('');
	let request = 0;

	function message(e: unknown) {
		return e instanceof ApiError || e instanceof Error ? e.message : String(e);
	}

	async function load(target: number) {
		const token = ++request;
		loading = true;
		error = '';
		try {
			const result = await merge.preview(
				target,
				ids.filter((id) => id !== target)
			);
			if (token !== request) return;
			preview = result;
			if (!books.length) {
				const byId = new Map([result.target, ...result.sources].map((b) => [b.id, b]));
				books = ids.map((id) => byId.get(id)).filter((b): b is BookListItem => !!b);
			}
		} catch (e) {
			if (token !== request) return;
			preview = null;
			error = message(e);
		} finally {
			if (token === request) loading = false;
		}
	}

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			dialog.showModal();
			books = [];
			preview = null;
			targetId = ids[0] ?? null;
			if (targetId !== null) load(targetId);
		} else if (!open && dialog.open) dialog.close();
	});

	function choose(id: number) {
		if (id === targetId || merging) return;
		targetId = id;
		load(id);
	}

	async function confirm() {
		if (targetId === null || !preview || merging) return;
		merging = true;
		error = '';
		const keep = targetId;
		try {
			const result = await merge.run(
				keep,
				ids.filter((id) => id !== keep)
			);
			if (result.failed.length) {
				const first = result.failed[0];
				error = `${result.deleted.length} merged; ${result.failed.length} could not be merged (${first.message}).`;
				await invalidateAll();
				return;
			}
			open = false;
			ondone?.();
			await invalidateAll();
			await goto(`${base}/book/${keep}`);
		} catch (e) {
			error = message(e);
		} finally {
			merging = false;
		}
	}
</script>

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	class="m-auto max-h-[90dvh] w-[min(36rem,calc(100vw-2rem))] overflow-y-auto rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
	aria-labelledby="merge-title"
>
	<div class="p-5">
		<p class="eyebrow">Merge {ids.length} books</p>
		<h2 id="merge-title" class="font-serif text-2xl">Which book stays on the shelf?</h2>
		<p class="mt-1 text-sm text-muted">
			Its metadata and cover are kept. Formats it lacks are copied in from the others, which are then deleted.
		</p>
		<p class="mt-1 text-xs text-subtle">
			For duplicates: the same book imported twice, say once as EPUB and once as PDF, becomes one book with both files.
		</p>

		{#if books.length}
			<ul class="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3" role="radiogroup" aria-label="Book to keep">
				{#each books as book (book.id)}
					{@const kept = book.id === targetId}
					<li>
						<button
							type="button"
							role="radio"
							aria-checked={kept}
							disabled={merging}
							onclick={() => choose(book.id)}
							class="flex w-full flex-col items-center gap-2 rounded-card border p-2 text-center transition disabled:opacity-60 {kept
								? 'border-accent bg-accent/10'
								: 'border-line hover:border-accent/60'}"
						>
							<span class="relative block aspect-[2/3] w-20 overflow-hidden rounded-[2px] bg-sidebar shadow-[0_6px_14px_rgb(0_0_0/0.45)] ring-1 ring-line">
								{#if book.cover_url}
									<img src={book.cover_url} alt="" class="h-full w-full object-cover" loading="lazy" />
								{:else}
									<span class="flex h-full items-center justify-center p-1 font-serif text-xs leading-tight text-muted">{book.title}</span>
								{/if}
								{#if kept}
									<span class="absolute right-1 top-1 rounded-full bg-accent p-0.5 text-bg"><Icon name="check" size={12} /></span>
								{/if}
							</span>
							<span class="line-clamp-2 text-sm leading-snug {kept ? 'text-accent' : ''}">{book.title}</span>
							<span class="line-clamp-1 text-xs text-subtle">{book.authors.join(', ')}</span>
							<span class="text-[0.7rem] uppercase tracking-wide text-muted">{book.formats.join(' · ') || 'no files'}</span>
						</button>
					</li>
				{/each}
			</ul>
		{:else if loading}
			<p class="mt-4 text-sm text-muted" role="status">Looking at the books…</p>
		{/if}

		{#if preview}
			<div class="mt-4 space-y-3 border-t border-line pt-4 text-sm" class:opacity-60={loading}>
				<div>
					<p class="eyebrow mb-1">“{preview.target.title}” ends up with</p>
					<p class="flex flex-wrap gap-1.5">
						{#each preview.resulting_formats as fmt (fmt)}
							{@const gained = preview.formats_gained.find((g) => g.format === fmt)}
							<span class="chip py-0.5 text-xs {gained ? 'border-accent text-accent' : ''}" title={gained ? `from ${gained.from_title}` : 'already there'}>
								{fmt}{gained ? ' +' : ''}
							</span>
						{:else}
							<span class="text-muted">no files</span>
						{/each}
					</p>
					{#if !preview.formats_gained.length}
						<p class="mt-1 text-xs text-muted">No new formats: it already has every format the others have.</p>
					{/if}
				</div>
				{#if preview.formats_skipped.length}
					<p class="text-xs text-muted">
						Dropped as duplicates:
						{preview.formats_skipped.map((s) => `${s.format} of “${s.from_title}”`).join(', ')}.
					</p>
				{/if}
				<div class="rounded-card border border-danger/40 bg-danger/10 p-3">
					<p class="eyebrow mb-1 text-danger">Deleted for good</p>
					<ul class="list-inside list-disc">
						{#each preview.deleted as book (book.id)}
							<li class="break-words">{book.title}</li>
						{/each}
					</ul>
				</div>
			</div>
		{/if}

		{#if error}
			<p class="mt-3 flex items-start gap-2 text-sm text-danger" role="alert"><Icon name="alert" size={16} />{error}</p>
		{/if}

		<div class="mt-5 flex flex-wrap justify-end gap-2">
			<button type="button" class="btn-ghost" disabled={merging} onclick={() => (open = false)}>Cancel</button>
			<button
				type="button"
				class="btn-outline max-w-full truncate border-danger text-danger disabled:opacity-50"
				disabled={!preview || loading || merging}
				onclick={confirm}
			>
				{merging ? 'Merging…' : `Merge into “${preview?.target.title ?? '…'}”`}
			</button>
		</div>
	</div>
</dialog>
