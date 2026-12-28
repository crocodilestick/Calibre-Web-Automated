<script lang="ts">
	// One new book on the Review page: a line on the shelf that opens into its metadata.
	import { base } from '$app/paths';
	import { review, type ReviewDetail, type ReviewItem, type ReviewSide } from '$api';
	import { edit } from '$lib/api/edit';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { Task } from '$lib/task.svelte';
	import ReviewCompare from './ReviewCompare.svelte';
	import { FIELD_LABELS, FLAG_LABELS, matchText, sourceText, valueText } from './labels';
	import { inSentence } from '$lib/i18n';

	let {
		item,
		open,
		selected = false,
		ontoggle,
		onselect,
		onsettled
	}: {
		item: ReviewItem;
		open: boolean;
		selected?: boolean;
		ontoggle: () => void;
		onselect?: (on: boolean) => void;
		onsettled: (message: string) => void;
	} = $props();
	const reviewed = $derived(!!item.reviewed_at);

	const book = $derived(item.book);
	const authors = $derived(book.authors.join(', '));
	const panelId = $derived(`review-${item.book_id}`);

	let detail = $state<ReviewDetail | null>(null);
	let picks = $state<Record<string, ReviewSide>>({});
	const loading = new Task();
	const saving = new Task();
	let removing = $state(false);

	$effect(() => {
		if (!open) return;
		picks = {};
		loading.run(() => review.get(item.book_id)).then((r) => {
			if (r) detail = r;
		});
	});

	async function approve() {
		if (await saving.run(() => review.approve(item.book_id, picks))) onsettled(`Approved “${book.title}”.`);
	}
	async function restore() {
		if (await saving.run(() => review.restore(item.book_id, picks))) onsettled(`Saved your choices for “${book.title}”.`);
	}
	async function applyMatch() {
		const r = await saving.run(() => review.applyMatch(item.book_id));
		if (r) {
			detail = r;
			picks = {};
		}
	}
	async function remove() {
		// 204: run() can't tell an empty answer from a failure, so look at the error.
		await saving.run(() => edit.remove(item.book_id));
		if (!saving.error) onsettled(`Removed “${book.title}” from the library.`);
	}
	function useFile() {
		picks = Object.fromEntries((detail?.fields ?? []).filter((f) => f.current !== 'file' && !f.gone.includes('file')).map((f) => [f.name, 'file']));
	}

	const changed = $derived(new Set(detail?.fields.map((f) => f.name)));
	const rest = $derived(
		detail
			? Object.keys(FIELD_LABELS).filter((n) => n !== 'cover' && !changed.has(n)).map((n) => ({ name: n, text: valueText(n, detail!.values[n] ?? null) }))
			: []
	);
	const present = $derived(rest.filter((r) => r.text));
	const missing = $derived(rest.filter((r) => !r.text).map((r) => inSentence(FIELD_LABELS[r.name])));
	const when = $derived(new Date(item.added_at));
</script>

<li class="row" class:open>
	<div class="flex items-start">
	{#if onselect}
		<label class="grid min-h-11 w-11 shrink-0 cursor-pointer place-items-center self-stretch">
			<input type="checkbox" class="size-4 accent-[var(--color-accent)]" checked={selected} aria-label="Select {book.title}"
				onchange={(e) => onselect(e.currentTarget.checked)} />
		</label>
	{/if}
	<button class="head" type="button" aria-expanded={open} aria-controls={panelId} onclick={ontoggle}>
		<span class="w-12 shrink-0 self-end sm:w-14">
			<Cover src={book.cover_url} srcset={book.cover_srcset} alt="" title={book.title} author={authors} seed={book.id} />
		</span>
		<span class="min-w-0 flex-1 pb-3">
			<span class="block font-serif text-lg leading-tight sm:text-xl">{book.title}</span>
			<span class="block truncate text-sm text-muted">{authors}</span>
			<span class="mt-1 block text-xs text-subtle">
				{book.formats.join(', ')} · {sourceText(item)} ·
				<time datetime={item.added_at} title={when.toLocaleString()}>{when.toLocaleDateString()}</time>{item.merged ? ' · added to a book you already had' : ''}{reviewed ? ` · approved by ${item.reviewed_by}` : ''}
			</span>
			{#if item.flags.length || item.held || item.fetching}
				<span class="mt-2 flex flex-wrap gap-1.5">
					{#if item.held}<span class="slip held">Hidden until approved</span>{/if}
					{#if item.fetching}<span class="slip held">Still fetching metadata</span>{/if}
					{#each item.flags as flag (flag)}<span class="slip">{FLAG_LABELS[flag]}</span>{/each}
				</span>
			{/if}
		</span>
		<Icon name="chevron_down" size={18} class="mt-3 shrink-0 text-subtle transition-transform {open ? 'rotate-180' : ''}" />
	</button>
	</div>

	{#if open}
		<div id={panelId} class="px-4 pt-4 pb-5">
			{#if loading.error}
				<Notice kind="error">{loading.error}</Notice>
			{:else if !detail}
				<p class="text-sm text-muted">Opening…</p>
			{:else}
				{#if detail.match || detail.fetching}<p class="mb-4 text-sm text-muted">{matchText(detail.match, detail.fetching)}</p>{/if}
				{#if !reviewed && detail.match?.closest}
					<div class="mb-4 flex flex-wrap items-center gap-3">
						<button class="btn-outline" disabled={saving.busy} onclick={applyMatch}>Use this match</button>
						{#if detail.match.closest.url?.startsWith('https://')}
							<a class="text-sm text-accent" href={detail.match.closest.url} target="_blank" rel="noopener noreferrer">View it ↗</a>
						{/if}
					</div>
				{/if}

				{#if detail.fields.length}
					<ReviewCompare fields={detail.fields} {picks} title={book.title} author={authors} seed={book.id}
						onpick={(name, side) => (picks = { ...picks, [name]: side })} />
				{/if}

				{#if present.length}
					<h4 class="eyebrow mt-5 mb-2">{detail.fields.length ? 'Left as it was' : 'From the file'}</h4>
					<dl class="facts">
						{#each present as r (r.name)}
							<dt>{FIELD_LABELS[r.name]}</dt>
							<dd class={r.name === 'description' ? 'line-clamp-4' : ''}>{r.text}</dd>
						{/each}
					</dl>
				{/if}
				{#if missing.length}<p class="mt-3 text-sm text-subtle">Not filled in: {missing.join(', ')}.</p>{/if}
				{#if item.filename}<p class="mt-1 text-xs break-all text-subtle">File: {item.filename}</p>{/if}

				{#if saving.error}<div class="mt-4"><Notice kind="error">{saving.error}</Notice></div>{/if}
				<div class="mt-5 flex flex-wrap items-center gap-2">
					{#if !reviewed}
						<button class="btn-primary" disabled={saving.busy} onclick={approve}>{saving.busy ? 'Saving…' : 'Approve'}</button>
					{:else if detail.fields.length}
						<button class="btn-primary" disabled={saving.busy || !Object.keys(picks).length} onclick={restore}>{saving.busy ? 'Saving…' : 'Save choices'}</button>
					{/if}
					{#if detail.fields.length}
						<button class="btn-outline" disabled={saving.busy} onclick={useFile}>Use all file values</button>
					{/if}
					<a class="btn-ghost" href="{base}/book/{item.book_id}/edit">Edit</a>
					<a class="btn-ghost" href="{base}/book/{item.book_id}">Open book</a>
					<button class="btn-ghost ml-auto text-danger" disabled={saving.busy} onclick={() => (removing = true)}>Remove</button>
				</div>
			{/if}
		</div>
	{/if}
	<div class="plank" aria-hidden="true"></div>
</li>

<ConfirmDialog bind:open={removing} title="Remove this book?" confirmLabel="Remove" danger onconfirm={remove}>
	“{book.title}” and its files are deleted from the library. This can’t be undone.
</ConfirmDialog>

<style>
	.row {
		overflow: hidden;
		border-radius: 3px;
		transition: background-color 150ms ease;
	}
	.row.open,
	.row:hover {
		background: var(--color-surface);
	}
	.head {
		display: flex;
		min-width: 0;
		flex: 1;
		align-items: flex-start;
		gap: 1rem;
		padding: 0.75rem 1rem 0;
		text-align: left;
		cursor: pointer;
	}
	/* A paper slip tucked into the book. */
	.slip {
		border-left: 3px solid var(--color-accent);
		background: var(--color-accent-soft);
		padding: 0.1rem 0.55rem;
		font-size: 0.75rem;
		color: var(--color-fg);
	}
	.slip.held {
		border-left-color: var(--color-line);
		background: var(--color-surface-2);
		color: var(--color-muted);
	}
	.plank {
		height: 0.5rem;
		background: linear-gradient(var(--color-wood-lip), var(--color-wood));
		box-shadow: 0 5px 10px rgb(0 0 0 / 0.25);
	}
	.facts {
		display: grid;
		grid-template-columns: 6.5rem minmax(0, 1fr);
		gap: 0.35rem 1rem;
		font-size: 0.875rem;
	}
	.facts dt {
		color: var(--color-subtle);
	}
	.facts dd {
		overflow-wrap: anywhere;
	}
</style>
