<script lang="ts">
	// "Edit all at once": one set of changes applied to every selected book
	// (POST /books/bulk/edit). Tags are added or removed per book, so each book keeps its
	// other tags; every other field is left alone unless you choose Set or Clear.
	import { invalidateAll } from '$app/navigation';
	import { ApiError, bulk, type BulkEdit, type BulkFailure, type BulkSummary } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';
	import ValueSearch from '$lib/components/shelves/ValueSearch.svelte';

	let {
		open = $bindable(false),
		ids,
		ondone
	}: { open?: boolean; ids: number[]; ondone?: (ok: number[], failed: BulkFailure[]) => void } = $props();

	type Mode = 'keep' | 'set' | 'clear';
	interface Fields {
		authors: { mode: Mode; value: string[] };
		series: { mode: Mode; value: string };
		publisher: { mode: Mode; value: string };
		languages: { mode: Mode; value: string[] };
		rating: { mode: Mode; value: number };
		pubdate: { mode: Mode; value: string };
	}

	const blank = (): Fields => ({
		authors: { mode: 'keep', value: [] },
		series: { mode: 'keep', value: '' },
		publisher: { mode: 'keep', value: '' },
		languages: { mode: 'keep', value: [] },
		rating: { mode: 'keep', value: 0 },
		pubdate: { mode: 'keep', value: '' }
	});

	let dialog = $state<HTMLDialogElement>();
	let summary = $state<BulkSummary | null>(null);
	let loading = $state(false);
	let saving = $state(false);
	let error = $state('');
	let addTags = $state<string[]>([]);
	let removeTags = $state<string[]>([]);
	let fields = $state<Fields>(blank());
	let numbering = $state(false);
	let numberStart = $state('1');
	let numberFrom = $state<'order' | 'title'>('order');

	function message(e: unknown) {
		return e instanceof ApiError || e instanceof Error ? e.message : String(e);
	}

	async function load() {
		loading = true;
		error = '';
		try {
			summary = await bulk.summary(ids);
		} catch (e) {
			error = message(e);
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			addTags = [];
			removeTags = [];
			fields = blank();
			numbering = false;
			numberStart = '1';
			summary = null;
			error = '';
			dialog.showModal();
			load();
		} else if (!open && dialog.open) dialog.close();
	});

	function toggleRemove(name: string) {
		removeTags = removeTags.includes(name) ? removeTags.filter((t) => t !== name) : [...removeTags, name];
	}

	const start = $derived(Number(numberStart));
	const numberable = $derived(fields.series.mode !== 'clear');

	/** The request, or a reason it can't be sent yet. */
	const request = $derived.by((): { body: BulkEdit; lines: string[] } | { problem: string } => {
		const body: BulkEdit = {};
		const lines: string[] = [];
		const set: NonNullable<BulkEdit['set']> = {};
		if (addTags.length) {
			body.add_tags = addTags;
			lines.push(`Add tag${addTags.length > 1 ? 's' : ''} ${addTags.join(', ')}`);
		}
		if (removeTags.length) {
			body.remove_tags = removeTags;
			lines.push(`Remove tag${removeTags.length > 1 ? 's' : ''} ${removeTags.join(', ')}`);
		}
		const f = fields;
		if (f.authors.mode === 'set') {
			if (!f.authors.value.length) return { problem: 'Add at least one author, or leave Authors as they are.' };
			set.authors = f.authors.value;
			lines.push(`Authors: ${f.authors.value.join(' & ')}`);
		}
		if (f.series.mode === 'set') {
			if (!f.series.value.trim()) return { problem: 'Type a series name, or choose Clear.' };
			set.series = f.series.value.trim();
			lines.push(`Series: ${set.series}`);
		} else if (f.series.mode === 'clear') {
			set.series = null;
			lines.push('Remove from their series');
		}
		if (numbering && numberable && numberFrom === 'title') {
			body.series_numbering = { mode: 'title' };
			lines.push('Number each book from the number in its title (books without one keep theirs)');
		} else if (numbering && numberable) {
			if (!Number.isFinite(start) || start < 0) return { problem: 'The first number must be 0 or more.' };
			body.series_numbering = { mode: 'sequential', start };
			lines.push(`Number them ${start}, ${start + 1}, ${start + 2}… in the order you picked them`);
		}
		if (f.publisher.mode === 'set') {
			if (!f.publisher.value.trim()) return { problem: 'Type a publisher, or choose Clear.' };
			set.publisher = f.publisher.value.trim();
			lines.push(`Publisher: ${set.publisher}`);
		} else if (f.publisher.mode === 'clear') {
			set.publisher = null;
			lines.push('Clear the publisher');
		}
		if (f.languages.mode === 'set') {
			if (!f.languages.value.length) return { problem: 'Add a language, or choose Clear.' };
			set.languages = f.languages.value;
			lines.push(`Languages: ${f.languages.value.join(', ')}`);
		} else if (f.languages.mode === 'clear') {
			set.languages = [];
			lines.push('Clear the languages');
		}
		if (f.rating.mode === 'set') {
			if (!f.rating.value) return { problem: 'Pick a rating, or choose Clear.' };
			set.rating = f.rating.value;
			lines.push(`Rating: ${f.rating.value / 2} stars`);
		} else if (f.rating.mode === 'clear') {
			set.rating = null;
			lines.push('Clear the rating');
		}
		if (f.pubdate.mode === 'set') {
			if (!f.pubdate.value) return { problem: 'Pick a date, or choose Clear.' };
			set.pubdate = f.pubdate.value;
			lines.push(`Published: ${f.pubdate.value}`);
		} else if (f.pubdate.mode === 'clear') {
			set.pubdate = null;
			lines.push('Clear the published date');
		}
		if (Object.keys(set).length) body.set = set;
		if (!lines.length) return { problem: '' };
		return { body, lines };
	});

	async function apply() {
		if (!('body' in request) || saving) return;
		saving = true;
		error = '';
		try {
			const result = await bulk.edit(ids, request.body);
			open = false;
			ondone?.(result.ok, result.failed);
			await invalidateAll();
		} catch (e) {
			error = message(e);
		} finally {
			saving = false;
		}
	}

	function now(list: { name: string; count: number }[] | undefined, none = 'none') {
		if (!summary || !list) return '';
		if (!list.length) return `Now: ${none}`;
		if (list.length === 1) return `Now: ${list[0].name}${summary.count > 1 && list[0].count < summary.count ? ` (${list[0].count})` : ''}`;
		if (list.length === 2) return `Now: ${list.map((r) => `${r.name} (${r.count})`).join(', ')}`;
		return `Now: ${list.length} different`;
	}

	const plural = (n: number) => `${n} book${n === 1 ? '' : 's'}`;
</script>

{#snippet modes(key: keyof Fields, label: string, clearable = true)}
	<div class="flex shrink-0 rounded-full border border-line p-0.5 text-xs" role="radiogroup" aria-label="{label}: change">
		{#each (clearable ? ['keep', 'set', 'clear'] : ['keep', 'set']) as Mode[] as m (m)}
			<button
				type="button"
				role="radio"
				aria-checked={fields[key].mode === m}
				class="rounded-full px-2.5 py-1 transition-colors {fields[key].mode === m
					? m === 'clear'
						? 'bg-danger/20 text-danger'
						: m === 'set'
							? 'bg-accent text-accent-fg'
							: 'bg-surface-3 text-fg'
					: 'text-muted hover:text-fg'}"
				onclick={() => (fields[key].mode = m)}
			>
				{m === 'keep' ? 'Leave' : m === 'set' ? 'Set' : 'Clear'}
			</button>
		{/each}
	</div>
{/snippet}

{#snippet row(key: keyof Fields, label: string, hint: string, clearable: boolean, input: import('svelte').Snippet)}
	<div class="grid grid-cols-1 gap-2 border-t border-line py-3 sm:grid-cols-[8.5rem_minmax(0,1fr)]">
		<div>
			<p class="text-sm font-medium">{label}</p>
			{#if hint}<p class="text-xs break-words text-subtle">{hint}</p>{/if}
		</div>
		<div class="flex min-w-0 flex-col gap-2">
			<div class="flex flex-wrap items-center gap-2">
				{@render modes(key, label, clearable)}
				{#if fields[key].mode === 'clear'}
					<span class="text-xs text-danger">Removed from all {plural(ids.length)}</span>
				{/if}
			</div>
			{#if fields[key].mode === 'set'}{@render input()}{/if}
		</div>
	</div>
{/snippet}

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	class="m-auto max-h-[92dvh] w-[min(42rem,calc(100vw-2rem))] overflow-y-auto rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
	aria-labelledby="bulk-edit-title"
>
	<div class="p-5">
		<p class="eyebrow">Edit {plural(ids.length)} at once</p>
		<h2 id="bulk-edit-title" class="font-serif text-2xl">Change these books together</h2>
		<p class="mt-1 text-sm text-muted">Only what you touch changes. Everything else on each book stays as it is.</p>

		{#if loading && !summary}
			<p class="mt-4 text-sm text-muted" role="status">Reading the selected books…</p>
		{/if}

		<section class="mt-4" aria-labelledby="bulk-tags">
			<h3 id="bulk-tags" class="eyebrow mb-2">Tags</h3>
			<label class="mb-1 block text-sm" for="bulk-add-tags">Add to every book</label>
			<ChipsInput id="bulk-add-tags" bind:values={addTags} placeholder="Type a tag, then Enter" suggest="tag" label="Tag" boxClass="input" chipClass="chip gap-1 py-0.5 text-sm" />
			{#if summary?.tags.length}
				<p class="mt-3 mb-1 text-sm">Remove <span class="text-xs text-subtle">· tap a tag the selection has; the number is how many books have it</span></p>
				<ul class="flex max-h-40 flex-wrap gap-1.5 overflow-y-auto">
					{#each summary.tags as tag (tag.name)}
						{@const off = removeTags.includes(tag.name)}
						<li>
							<button
								type="button"
								aria-pressed={off}
								class="chip gap-1.5 py-1 text-sm {off ? '!border-danger !text-danger line-through' : ''}"
								onclick={() => toggleRemove(tag.name)}
							>
								{tag.name}<span class="text-xs opacity-70">{tag.count}</span>
							</button>
						</li>
					{/each}
				</ul>
			{:else if summary}
				<p class="mt-2 text-xs text-subtle">None of these books has a tag yet.</p>
			{/if}
		</section>

		<section class="mt-5" aria-label="Other fields">
			{#snippet authorsInput()}
				<label class="sr-only" for="bulk-authors">Authors</label>
				<ChipsInput id="bulk-authors" bind:values={fields.authors.value} separator="&" placeholder="Author name, then Enter" suggest="author" label="Author" boxClass="input" chipClass="chip gap-1 py-0.5 text-sm" />
				<p class="text-xs text-subtle">Replaces the authors of every selected book.</p>
			{/snippet}
			{@render row('authors', 'Authors', now(summary?.authors), false, authorsInput)}

			{#snippet seriesInput()}
				<ValueSearch field="series" label="Series" name="Series" operator="equal" placeholder="Series name" value={fields.series.value} onchange={(v) => (fields.series.value = v)} />
			{/snippet}
			{@render row('series', 'Series', now(summary?.series), true, seriesInput)}
			{#if numberable}
				<div class="-mt-1 mb-2 flex flex-wrap items-center gap-2 pl-0 text-sm sm:pl-[8.5rem]">
					<label class="flex items-center gap-2">
						<input type="checkbox" class="accent-accent" bind:checked={numbering} />
						Number them
					</label>
					<select class="input !w-auto !py-1" bind:value={numberFrom} aria-label="How to number" disabled={!numbering}>
						<option value="order">in the order you picked them, from</option>
						<option value="title">from the number in each title</option>
					</select>
					{#if numberFrom === 'order'}
						<input class="input !w-20 !py-1" inputmode="decimal" bind:value={numberStart} aria-label="First number" disabled={!numbering} />
					{/if}
				</div>
			{/if}

			{#snippet publisherInput()}
				<ValueSearch field="publisher" label="Publisher" name="Publisher" operator="equal" placeholder="Publisher" value={fields.publisher.value} onchange={(v) => (fields.publisher.value = v)} />
			{/snippet}
			{@render row('publisher', 'Publisher', now(summary?.publishers), true, publisherInput)}

			{#snippet languagesInput()}
				<label class="sr-only" for="bulk-languages">Languages</label>
				<ChipsInput id="bulk-languages" bind:values={fields.languages.value} placeholder="Add a language" suggest="language" label="Language" boxClass="input" chipClass="chip gap-1 py-0.5 text-sm" />
			{/snippet}
			{@render row('languages', 'Languages', now(summary?.languages.map((l) => ({ name: l.name, count: l.count }))), true, languagesInput)}

			{#snippet ratingInput()}
				<div class="flex items-center gap-1" role="radiogroup" aria-label="Rating">
					{#each [1, 2, 3, 4, 5] as star (star)}
						{@const v = fields.rating.value}
						{@const full = v >= star * 2}
						{@const half = !full && v === star * 2 - 1}
						<button
							type="button"
							role="radio"
							aria-checked={v === star * 2}
							aria-label="{star} star{star > 1 ? 's' : ''}"
							title="Click twice for a half star"
							class="relative text-2xl leading-none transition hover:scale-110 {full || half ? 'text-accent' : 'text-line'}"
							onclick={() => (fields.rating.value = v === star * 2 ? star * 2 - 1 : star * 2)}
						>
							{#if half}<span class="absolute inset-0 overflow-hidden text-accent" style="width:50%">★</span><span class="text-line">★</span>{:else}★{/if}
						</button>
					{/each}
				</div>
			{/snippet}
			{@render row('rating', 'Rating', '', true, ratingInput)}

			{#snippet pubdateInput()}
				<input class="input !w-48" type="date" bind:value={fields.pubdate.value} aria-label="Published" />
			{/snippet}
			{@render row('pubdate', 'Published', '', true, pubdateInput)}
		</section>

		<div class="mt-4 rounded-card border border-line bg-surface-2 p-3 text-sm" aria-live="polite">
			{#if 'lines' in request}
				<p class="eyebrow mb-1">On all {plural(ids.length)}</p>
				<ul class="list-inside list-disc space-y-0.5">
					{#each request.lines as line (line)}<li class="break-words">{line}</li>{/each}
				</ul>
			{:else}
				<p class="text-muted">{request.problem || 'Nothing to change yet.'}</p>
			{/if}
		</div>

		{#if error}
			<p class="mt-3 flex items-start gap-2 text-sm text-danger" role="alert"><Icon name="alert" size={16} />{error}</p>
		{/if}

		<div class="mt-5 flex flex-wrap justify-end gap-2">
			<button type="button" class="btn-ghost" disabled={saving} onclick={() => (open = false)}>Cancel</button>
			<button type="button" class="btn-primary" disabled={!('body' in request) || saving} onclick={apply}>
				{saving ? 'Saving…' : `Apply to ${plural(ids.length)}`}
			</button>
		</div>
	</div>
</dialog>
