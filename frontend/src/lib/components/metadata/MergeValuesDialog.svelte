<script lang="ts">
	import { metadataManager, type ManagedField, type ManagedPreview, type ManagedResult, type ManagedValue } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';
	import ForNewBooks from './ForNewBooks.svelte';
	import ManagerDialog from './ManagerDialog.svelte';
	import UsedByNote from './UsedByNote.svelte';
	import { FIELD_INFO, anyOf, count, nameList, withDraft } from './fields';

	// Merge the picked values into one (or, for tags, several) values, or rename one value.
	// The preview under the form says how many books change before anything is saved.
	let {
		open = $bindable(false),
		field,
		sources,
		values,
		multi,
		initial = [],
		ondone
	}: {
		open?: boolean;
		field: ManagedField;
		sources: ManagedValue[];
		/** Every value of the field. */
		values: ManagedValue[];
		multi: boolean;
		initial?: string[];
		ondone: (result: ManagedResult) => void;
	} = $props();

	const FEW = 6;
	const info = $derived(FIELD_INFO[field]);
	const rename = $derived(sources.length === 1);
	const codes = $derived(Object.fromEntries(values.filter((v) => v.code).map((v) => [v.code!, v.name])));

	let targets = $state<string[]>([]);
	let draft = $state('');
	let forNewBooks = $state(true);
	let allSources = $state(false);
	let preview = $state<ManagedPreview | null>(null);
	let loading = $state(false);
	let saving = $state(false);
	let error = $state('');
	let request = 0;

	function reset() {
		targets = initial.map((name) => values.find((v) => v.name === name)?.code ?? name);
		draft = '';
		forNewBooks = true;
		allSources = false;
		preview = null;
		error = '';
	}

	const pending = $derived(withDraft(field, targets, draft, multi));
	// As text: leaving the box turns what is typed into a chip, which asks for nothing new.
	const wanted = $derived(JSON.stringify(pending));

	$effect(() => {
		if (!open) return;
		const ids = sources.map((s) => s.id);
		const names: string[] = JSON.parse(wanted);
		const token = ++request;
		if (!names.length || !ids.length) {
			preview = null;
			loading = false;
			error = '';
			return;
		}
		loading = true;
		const timer = setTimeout(async () => {
			try {
				const result = await metadataManager.preview(field, ids, names);
				if (token !== request) return;
				preview = result;
				error = '';
			} catch (e) {
				if (token !== request) return;
				preview = null;
				error = e instanceof Error ? e.message : String(e);
			} finally {
				if (token === request) loading = false;
			}
		}, 250);
		return () => clearTimeout(timer);
	});

	function keep(v: ManagedValue) {
		const name = v.code ?? v.name;
		if (multi && targets.includes(name)) targets = targets.filter((t) => t !== name);
		else targets = multi ? [...targets, name] : [name];
		draft = '';
	}

	async function save() {
		if (!pending.length || !preview || saving) return;
		saving = true;
		error = '';
		try {
			const result = await metadataManager.merge(field, sources.map((s) => s.id), pending, ruled && forNewBooks);
			open = false;
			ondone(result);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			saving = false;
		}
	}

	const shown = (name: string) => codes[name] ?? name;
	const existingCount = (id: number | null) => values.find((v) => v.id === id)?.count ?? 0;
	const verb = $derived(rename && pending.length === 1 && preview?.targets?.[0]?.new ? 'Rename' : 'Merge');
	/** The names new books would no longer get. */
	const ruled = $derived(
		sources.map((s) => s.name).filter((n) => !(pending.length === 1 && shown(pending[0]).toLowerCase() === n.toLowerCase()))
	);
	const gone = $derived(sources.filter((s) => !(preview?.targets ?? []).some((t) => t.id === s.id)));
</script>

<ManagerDialog
	bind:open
	eyebrow={rename ? `${info.singular} · ${count(sources[0]?.count ?? 0, 'book')}` : `Merge ${count(sources.length, info.singular, info.plural)}`}
	title={rename ? `Rename or merge “${sources[0]?.name}”` : 'What should they become?'}
	onopen={reset}
	onsubmit={save}
>
	{#if !rename}
		<ul class="flex flex-wrap gap-1.5" aria-label="Values being merged">
			{#each allSources ? sources : sources.slice(0, FEW) as s (s.id)}
				<li class="max-w-full">
					<button
						type="button"
						class="chip py-1 text-left text-xs {pending.includes(s.code ?? s.name) ? 'border-accent text-accent' : ''}"
						title="Use “{s.name}” as the name"
						onclick={() => keep(s)}
					>
						{s.name}<span class="ml-1.5 text-subtle tabular-nums">{s.count}</span>
					</button>
				</li>
			{/each}
			{#if !allSources && sources.length > FEW}
				<li><button type="button" class="btn-ghost min-h-7 px-2 py-0 text-xs" onclick={() => (allSources = true)}>{sources.length - FEW} more</button></li>
			{/if}
		</ul>
		<p class="mt-1.5 text-xs text-subtle">Tap one to keep its name, or type a new one.</p>
	{/if}

	<label class="eyebrow mt-4 mb-1.5 block" for="mm-target">{multi ? 'New tag or tags' : `New ${info.singular}`}</label>
	<ChipsInput
		id="mm-target"
		bind:values={targets}
		bind:draft
		single={!multi}
		respell={field === 'languages' ? undefined : sources.map((s) => s.name)}
		suggest={info.suggest}
		label={info.one}
		names={codes}
		placeholder={rename ? sources[0]?.name : `Type a ${info.singular}`}
		boxClass="input focus-within:border-accent max-sm:text-base"
		chipClass="chip gap-1 border-accent/60 bg-accent/10 py-0.5 text-sm text-accent"
	/>
	{#if multi}<p class="mt-1 text-xs text-subtle">With several tags, every book gets all of them.</p>{/if}

	{#if preview && pending.length}
		<div class="mt-4 space-y-3 border-t border-line pt-4 text-sm transition-opacity" class:opacity-60={loading} aria-live="polite">
			<p>
				<span class="font-serif text-3xl text-accent tabular-nums">{preview.books.toLocaleString()}</span>
				<span class="text-muted">{preview.books === 1 ? 'book changes' : 'books change'}</span>
				{#if preview.sample.length}
					<span class="mt-0.5 line-clamp-2 block text-xs text-subtle">{preview.sample.map((b) => b.title).join(' · ')}{preview.books > preview.sample.length ? ' …' : ''}</span>
				{/if}
			</p>
			<ul class="space-y-1">
				{#each preview.targets ?? [] as t (t.name)}
					<li class="flex items-start gap-2">
						<Icon name={t.new ? 'plus' : 'check'} size={14} class="mt-1.5 shrink-0 text-accent" />
						<span class="min-w-0"><span class="mr-2 font-serif text-lg [overflow-wrap:anywhere]">{shown(t.name)}</span><span class="text-xs text-subtle">
							{#if t.new}new {info.singular}{:else if sources.some((s) => s.id === t.id)}{rename ? 'same value, new spelling' : 'kept'}{:else}already on {count(existingCount(t.id), 'book')}{/if}
						</span></span>
					</li>
				{/each}
			</ul>
			{#if gone.length && gone.length < sources.length}
				<p class="text-xs text-muted [overflow-wrap:anywhere]">Gone afterwards: {nameList(gone.map((s) => s.name), 4)}</p>
			{/if}
			<UsedByNote used={preview.used_by} moves />
			{#if ruled.length}
				<ForNewBooks bind:checked={forNewBooks} hint={`A new book with ${anyOf(ruled)} gets ${nameList(pending.map(shown), 3)}.`} />
			{/if}
		</div>
	{/if}

	{#if error}
		<p class="mt-3 flex items-start gap-2 text-sm text-danger" role="alert"><Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}</p>
	{/if}

	{#snippet footer()}
		<button type="button" class="btn-ghost" disabled={saving} onclick={() => (open = false)}>Cancel</button>
		<button type="submit" class="btn-primary" disabled={!preview || saving || !pending.length}>
			{#if saving}Saving…{:else if preview}{verb} · {count(preview.books, 'book')}{:else}{verb}{/if}
		</button>
	{/snippet}
</ManagerDialog>
