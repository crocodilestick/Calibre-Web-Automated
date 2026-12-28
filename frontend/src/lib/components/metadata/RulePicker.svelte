<script lang="ts">
	import { metadataManager, type ManagedField, type RuleLine } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import ManagerDialog from './ManagerDialog.svelte';
	import { FIELD_INFO, count, fold, nameList } from './fields';

	// Which rule the picked names go into. The rule then opens with them in it.
	let {
		open = $bindable(false),
		field,
		names,
		onpick
	}: {
		open?: boolean;
		field: ManagedField;
		/** The picked names; codes for languages. */
		names: string[];
		/** Without a line: a new rule. */
		onpick: (line?: RuleLine) => void;
	} = $props();

	const info = $derived(FIELD_INFO[field]);
	let lines = $state<RuleLine[] | null>(null);
	let filter = $state('');
	let error = $state('');
	let request = 0;

	async function load() {
		const token = ++request;
		lines = null;
		filter = error = '';
		try {
			const rules = await metadataManager.rules.list(field);
			if (token === request) lines = rules.lines;
		} catch (e) {
			if (token === request) error = e instanceof Error ? e.message : String(e);
		}
	}

	/** Rules these names can go into: not the one that gives the only name picked. */
	const usable = $derived(
		(lines ?? []).filter((l) => !l.kept && !(l.target_names.length === 1 && names.every((n) => n.toLowerCase() === l.target_names[0].toLowerCase())))
	);
	const query = $derived(fold(filter.trim()));
	const found = $derived(query ? usable.filter((l) => [...l.targets, ...l.sources.map((s) => s.name)].some((n) => fold(n).includes(query))) : usable);

	/** Ready to type in, but no keyboard over the list on phones. */
	function typeRightAway(box: HTMLInputElement) {
		if (matchMedia('(hover: hover)').matches) box.focus();
	}

	function choose(line?: RuleLine) {
		open = false;
		onpick(line);
	}
</script>

<ManagerDialog
	bind:open
	eyebrow={info.label}
	title={`Add ${count(names.length, info.singular, info.plural)} to a rule`}
	onopen={load}
	onsubmit={() => {
		if (query && found.length === 1) choose(found[0]);
	}}
>
	{#if error}
		<p class="flex items-start gap-2 text-sm text-danger" role="alert"><Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}</p>
	{:else if !lines}
		<p class="text-sm text-subtle" role="status">Loading…</p>
	{:else if !usable.length}
		<p class="text-sm text-muted">There is no rule to add to yet.</p>
	{:else}
		<label class="relative mb-3 block">
			<span class="sr-only">Filter rules</span>
			<Icon name="search" size={16} class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle" />
			<input class="input pl-9 max-sm:text-base" type="search" placeholder="Filter rules" autocomplete="off" spellcheck="false" bind:value={filter} {@attach typeRightAway} />
		</label>
		{#if found.length}
			<ul class="divide-y divide-line/70 overflow-hidden rounded-card border border-line">
				{#each found as line (line.target_names.join('\n'))}
					<li>
						<button type="button" class="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-surface-2 focus-visible:bg-surface-2" onclick={() => choose(line)}>
							<span class="min-w-0 flex-1 [overflow-wrap:anywhere]">
								<span class="block font-serif text-lg leading-snug {line.targets.length ? 'text-accent' : 'text-muted italic'}">{line.targets.length ? line.targets.join(', ') : 'Left out'}</span>
								<span class="block text-xs text-subtle">{nameList(line.sources.map((s) => s.name), 4)}</span>
							</span>
							<Icon name="chevron_right" size={16} class="shrink-0 text-subtle" />
						</button>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="py-6 text-center font-serif text-lg text-muted italic">Nothing matches “{filter.trim()}”.</p>
		{/if}
	{/if}

	{#snippet footer()}
		<button type="button" class="btn-ghost" onclick={() => (open = false)}>Cancel</button>
		<button type="button" class="btn-outline" onclick={() => choose()}><Icon name="plus" size={16} />New rule</button>
	{/snippet}
</ManagerDialog>
