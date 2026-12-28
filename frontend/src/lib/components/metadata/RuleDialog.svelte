<script lang="ts">
	import { metadataManager, type ManagedField, type RulePreview } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import ChipsInput from '$lib/night-shelf/ChipsInput.svelte';
	import ManagerDialog from './ManagerDialog.svelte';
	import UsedByNote from './UsedByNote.svelte';
	import { FIELD_INFO, count, nameList, withDraft, withoutOutcome } from './fields';

	// One rule: names a new book may come with, and what it gets for them. The preview shows
	// what the same rule would change in the library.
	let {
		open = $bindable(false),
		field,
		multi,
		sources: startSources = [],
		adding = [],
		targets: startTargets = [],
		names = {},
		editing = false,
		ondone
	}: {
		open?: boolean;
		field: ManagedField;
		multi: boolean;
		sources?: string[];
		/** Names to put into the rule, in front of the ones it has. */
		adding?: string[];
		targets?: string[];
		/** Languages: code to name. */
		names?: Record<string, string>;
		/** The line exists already; names taken out of it lose their rule. */
		editing?: boolean;
		ondone: (books: number, change: number | null) => void;
	} = $props();

	const info = $derived(FIELD_INFO[field]);

	let sources = $state<string[]>([]);
	let targets = $state<string[]>([]);
	let sourceDraft = $state('');
	let targetDraft = $state('');
	let leaveOut = $state(false);
	let apply = $state(true);
	let preview = $state<RulePreview | null>(null);
	let loading = $state(false);
	let saving = $state(false);
	let error = $state('');
	let request = 0;

	function reset() {
		sources = withDraft(field, [...adding, ...startSources], '');
		targets = [...startTargets];
		sourceDraft = targetDraft = '';
		leaveOut = editing && !startTargets.length;
		apply = true;
		preview = null;
		error = '';
	}

	const typed = $derived(withDraft(field, sources, sourceDraft));
	const to = $derived(leaveOut ? [] : withDraft(field, targets, targetDraft, multi));
	const from = $derived(withoutOutcome(typed, to));
	const isOutcome = (value: string) => to.length === 1 && value.toLowerCase() === to[0].toLowerCase();
	const complete = $derived(from.length > 0 && (leaveOut || to.length > 0));

	// As text: leaving a box turns what is typed into a chip, which asks for nothing new.
	const wanted = $derived(JSON.stringify({ sources: from, targets: to, instead_of: editing ? startSources : [] }));

	$effect(() => {
		if (!open) return;
		const body = JSON.parse(wanted);
		const token = ++request;
		if (!complete) {
			preview = null;
			loading = false;
			error = '';
			return;
		}
		loading = true;
		const timer = setTimeout(async () => {
			try {
				const result = await metadataManager.rules.preview(field, body);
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

	async function save() {
		if (!complete || !preview || saving) return;
		saving = true;
		error = '';
		try {
			const r = await metadataManager.rules.save(field, {
				sources: from,
				targets: to,
				instead_of: editing ? startSources : [],
				apply: apply && preview.books > 0
			});
			open = false;
			ondone(r.books_changed, r.change);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			saving = false;
		}
	}

	const chip = 'chip gap-1 py-0.5 text-sm';
	const side = 'flex min-h-10 flex-1 items-center justify-center rounded-full px-4 text-sm transition-colors';
</script>

<ManagerDialog bind:open eyebrow={info.label} title={editing ? 'Edit rule' : 'New rule'} onopen={reset} onsubmit={save}>
	<label class="eyebrow mb-1.5 block" for="mr-from">When a new book has</label>
	<ChipsInput
		id="mr-from"
		bind:values={sources}
		bind:draft={sourceDraft}
		suggest={info.suggest}
		label={info.one}
		{names}
		blocked={(value) => (isOutcome(value) ? 'What it becomes' : undefined)}
		placeholder={`Type a ${info.singular}`}
		boxClass="input max-h-44 overflow-y-auto focus-within:border-accent max-sm:text-base"
		chipClass={chip}
	/>
	{#if field !== 'languages'}<p class="mt-1 text-xs text-subtle">A * stands for any text: “*fantasy*” finds “Epic Fantasy” and “Fantasy & Magic”. Capitals don't matter.</p>{/if}

	{#if from.length < typed.length}
		<p class="mt-1 text-xs text-muted" role="status">“{names[to[0]] ?? to[0]}” is what the others become. It stays as it is, so the rule leaves it out of this list.</p>
	{/if}

	<div class="mt-4 mb-2 flex rounded-full border border-line p-1" role="radiogroup" aria-label="What happens">
		<button type="button" role="radio" aria-checked={!leaveOut} class="{side} {leaveOut ? 'text-muted hover:text-fg' : 'bg-accent font-bold text-accent-fg'}" onclick={() => (leaveOut = false)}>It becomes</button>
		<button type="button" role="radio" aria-checked={leaveOut} class="{side} {leaveOut ? 'bg-accent font-bold text-accent-fg' : 'text-muted hover:text-fg'}" onclick={() => (leaveOut = true)}>Leave it out</button>
	</div>
	{#if !leaveOut}
		<label class="sr-only" for="mr-to">It becomes</label>
		<ChipsInput
			id="mr-to"
			bind:values={targets}
			bind:draft={targetDraft}
			single={!multi}
			suggest={info.suggest}
			label={info.one}
			{names}
			placeholder={multi ? 'One tag or several' : `Type a ${info.singular}`}
			boxClass="input focus-within:border-accent max-sm:text-base"
			chipClass="{chip} border-accent/60 bg-accent/10 text-accent"
		/>
	{/if}

	{#if preview && complete}
		<div class="mt-4 space-y-3 border-t border-line pt-4 text-sm transition-opacity" class:opacity-60={loading} aria-live="polite">
			{#if preview.replaces.length}
				<div class="rounded-xl bg-surface-2/70 px-3 py-2 text-xs text-muted">
					<p>Takes the place of {count(preview.replaces.length, 'rule')}:</p>
					<ul class="mt-1 list-disc pl-4 [overflow-wrap:anywhere]">
						{#each preview.replaces.slice(0, 5) as r (r.source)}
							<li>{#if r.targets.length}“{r.source}” becomes {nameList(r.targets)}{:else}“{r.source}” is left out{/if}</li>
						{/each}
						{#if preview.replaces.length > 5}<li>and {preview.replaces.length - 5} more</li>{/if}
					</ul>
				</div>
			{/if}
			{#if preview.books}
				<label class="flex cursor-pointer items-start gap-3 rounded-xl border px-3 py-2.5 transition-colors {apply ? 'border-accent/60 bg-accent/10' : 'border-line'}">
					<input type="checkbox" class="mt-0.5 size-4 shrink-0 accent-accent" bind:checked={apply} />
					<span class="min-w-0">
						<span class="block font-medium text-fg">Fix the {count(preview.books, 'book')} that {preview.books === 1 ? 'has' : 'have'} it now</span>
						<span class="mt-1.5 flex flex-wrap gap-1">
							{#each preview.library.slice(0, 6) as v (v.name)}
								<span class="max-w-full rounded-full border border-line px-2 py-px text-xs text-muted [overflow-wrap:anywhere]">{v.name} <span class="text-subtle tabular-nums">{v.count}</span></span>
							{/each}
							{#if preview.library_total > 6}<span class="px-1 text-xs text-subtle">and {preview.library_total - 6} more</span>{/if}
						</span>
					</span>
				</label>
				{#if apply}<UsedByNote used={preview.used_by} moves={to.length > 0} />{/if}
			{:else}
				<p class="text-subtle">No book in the library has it now.</p>
			{/if}
		</div>
	{/if}

	{#if error}
		<p class="mt-3 flex items-start gap-2 text-sm text-danger" role="alert"><Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}</p>
	{/if}

	{#snippet footer()}
		<button type="button" class="btn-ghost" disabled={saving} onclick={() => (open = false)}>Cancel</button>
		<button type="submit" class="btn-primary" disabled={!preview || saving || !complete}>
			{#if saving}Saving…{:else if preview?.books && apply}Save · {count(preview.books, 'book')}{:else}Save{/if}
		</button>
	{/snippet}
</ManagerDialog>
