<script lang="ts">
	// "Filled by IBDb and Hardcover" under a book's details: what automatic fetching changed
	// (cps/api/metadata.py), field by field, with undo. For people who can edit the book;
	// nothing shows when nothing was fetched.
	import { invalidateAll } from '$app/navigation';
	import { metadata, type FetchedChange, type FetchedField, type MetadataFetch } from '$lib/api/metadata';
	import Icon from '$lib/components/Icon.svelte';
	import { FIELD_LABEL, changeText, nameList } from '$lib/fetched-metadata';
	import { formatDate } from '$lib/format';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import { inSentence } from '$lib/i18n';

	let { bookId, class: className = '' }: { bookId: number; class?: string } = $props();

	let fetched = $state<MetadataFetch | null>(null);
	let dialog = $state<HTMLDialogElement>();
	let note = $state('');
	const undo = new Task();
	const canEdit = $derived(session.can('edit') || session.can('admin'));

	$effect(() => {
		const id = bookId;
		fetched = null;
		if (!canEdit) return;
		metadata
			.fetched(id)
			.then((r) => id === bookId && (fetched = r.fetch))
			.catch(() => {});
	});

	const restorable = (c: FetchedChange) => !c.edited_since && (c.field !== 'cover' || !c.old || c.kept_cover);
	const some = $derived(fetched?.changes.some(restorable) ?? false);

	async function putBack(fields?: FetchedField[]) {
		if (!fetched) return;
		const id = bookId;
		const done = await undo.run(() => metadata.undoFetch(id, fetched!.id, fields));
		if (!done) return;
		await invalidateAll();
		const next = await metadata.fetched(id).catch(() => ({ fetch: null }));
		if (id !== bookId) return;
		const kept = done.kept.map((f) => inSentence(FIELD_LABEL[f]));
		note = kept.length ? `Left alone: ${nameList(kept)}, changed since the fetch.` : '';
		// After "Undo all" the change is closed; an older one, if any, is not brought up now.
		fetched = fields ? next.fetch : null;
		if (!fetched && !note) dialog?.close();
	}
</script>

{#if fetched}
	<p class="flex flex-wrap items-baseline gap-x-2 text-sm text-subtle {className}">
		<span>Filled by {nameList(fetched.providers)}</span>
		<button type="button" class="text-accent hover:underline" onclick={() => dialog?.showModal()}>See changes</button>
	</p>
{/if}

<dialog bind:this={dialog} aria-labelledby="fetched-title" onclose={() => (note = '')}
	onclick={(e) => e.target === dialog && dialog?.close()}
	class="m-auto max-h-[min(44rem,calc(100dvh-2rem))] w-[min(40rem,calc(100vw-2rem))] overflow-hidden rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60">
	<div class="flex max-h-[inherit] flex-col">
		<header class="flex items-start justify-between gap-4 border-b border-line px-5 py-4">
			<div>
				<h2 id="fetched-title" class="font-serif text-xl">Fetched metadata</h2>
				{#if fetched}<p class="mt-0.5 text-sm text-muted">{formatDate(fetched.fetched_at)}</p>{/if}
			</div>
			<button type="button" class="btn-ghost !p-2" aria-label="Close" onclick={() => dialog?.close()}><Icon name="x" size={16} /></button>
		</header>
		<div class="min-h-0 overflow-y-auto px-5">
			{#if undo.error}<p role="alert" class="mt-4 text-sm text-danger">{undo.error}</p>{/if}
			{#if note}<p role="status" class="py-4 text-sm text-muted">{note}</p>{/if}
			<ul class="divide-y divide-line/70">
				{#each fetched?.changes ?? [] as c (c.field)}
					{@const text = changeText(c)}
					<li class="flex items-start gap-4 py-3.5">
						<div class="min-w-0 flex-1">
							<p class="eyebrow">{FIELD_LABEL[c.field]} <span class="font-normal tracking-normal text-subtle normal-case">· {c.provider}</span></p>
							<p class="mt-1 line-clamp-3 text-[0.95rem] break-words">{text.now}</p>
							{#if text.before}<p class="mt-0.5 line-clamp-2 text-sm break-words text-subtle">Was: {text.before}</p>{/if}
						</div>
						{#if c.edited_since}
							<span class="shrink-0 pt-1 text-xs text-subtle">Edited since</span>
						{:else if restorable(c)}
							<button type="button" class="btn-ghost shrink-0 text-sm" disabled={undo.busy}
								aria-label="Undo {inSentence(FIELD_LABEL[c.field])}" onclick={() => putBack([c.field])}>Undo</button>
						{:else}
							<span class="shrink-0 pt-1 text-xs text-subtle" title="Replaced covers are kept for 30 days">Old cover gone</span>
						{/if}
					</li>
				{/each}
			</ul>
		</div>
		<footer class="flex justify-end gap-2 border-t border-line px-5 py-3.5">
			<button type="button" class="btn-ghost" onclick={() => dialog?.close()}>Close</button>
			{#if some}
				<button type="button" class="btn-outline" disabled={undo.busy} onclick={() => putBack()}>{undo.busy ? 'Undoing…' : 'Undo all'}</button>
			{/if}
		</footer>
	</div>
</dialog>
