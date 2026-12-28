<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { metadataManager, type RuleImport, type RuleLine, type RuleOptions, type ValueRules } from '$api';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import ManagerDialog from '$lib/components/metadata/ManagerDialog.svelte';
	import RuleDialog from '$lib/components/metadata/RuleDialog.svelte';
	import RuleFile from '$lib/components/metadata/RuleFile.svelte';
	import RuleLines from '$lib/components/metadata/RuleLines.svelte';
	import RuleTry from '$lib/components/metadata/RuleTry.svelte';
	import { FIELD_INFO, count, fold, nameList } from '$lib/components/metadata/fields';
	import { say, sayError } from '$lib/components/metadata/notice.svelte';

	let { data } = $props();
	const field = $derived(data.field);
	const info = $derived(FIELD_INFO[field]);
	const rules = $derived(data.rules);
	const names = $derived(
		field === 'languages' ? Object.fromEntries(rules.lines.flatMap((l) => [...l.sources.map((s) => [s.source, s.name]), ...l.target_names.map((c, i) => [c, l.targets[i]])])) : {}
	);

	const refresh = () => invalidate('app:metadata');

	// --- the list ---------------------------------------------------------------------
	const MANY = 12;
	const PAGE = 25;
	let filter = $state('');
	let shownLines = $state(PAGE);
	$effect(() => {
		void field;
		filter = '';
	});
	const query = $derived(fold(filter.trim()));

	/** Names that stay as they are get one line together, at the end. */
	const lines = $derived.by(() => {
		const kept = rules.lines.filter((l) => l.kept);
		const list = rules.lines.filter((l) => !l.kept);
		if (kept.length)
			list.push({
				targets: [],
				target_names: [],
				sources: kept.flatMap((l) => l.sources),
				hits: kept.reduce((n, l) => n + l.hits, 0),
				last_hit: Math.max(...kept.map((l) => l.last_hit ?? 0)) || null,
				kept: true
			});
		return list;
	});
	const found = $derived(query ? lines.filter((l) => [...l.targets, ...l.sources.map((s) => s.name)].some((n) => fold(n).includes(query))) : lines);
	$effect(() => {
		void query;
		shownLines = PAGE;
	});

	// --- add, edit, delete --------------------------------------------------------------
	let ruleOpen = $state(false);
	let start = $state<{ sources: string[]; targets: string[]; editing: boolean }>({ sources: [], targets: [], editing: false });
	function edit(line: RuleLine) {
		start = { sources: line.sources.map((s) => s.source), targets: line.target_names, editing: true };
		ruleOpen = true;
	}
	function add(source?: string) {
		start = { sources: source ? [source] : [], targets: [], editing: false };
		ruleOpen = true;
	}
	async function saved(books: number, change: number | null) {
		say(books ? `Rule saved, and ${count(books, 'book')} changed.` : 'Rule saved.', { field, change });
		await refresh();
	}

	let deleteOpen = $state(false);
	let deleting = $state<RuleLine | null>(null);
	async function remove() {
		if (!deleting) return;
		try {
			await metadataManager.rules.remove(field, deleting.sources.map((s) => s.source));
			say('Rule deleted. Books that are in the library stay as they are.');
			await refresh();
		} catch (e) {
			sayError(e);
		}
	}

	// --- books that are in the library already -------------------------------------------
	let applyOpen = $state(false);
	let applying = $state(false);
	async function apply() {
		if (applying) return;
		applying = true;
		try {
			const r = await metadataManager.rules.apply(field);
			say(`Fixed ${count(r.books_changed, 'book')}.`, { field, change: r.change });
			await refresh();
		} catch (e) {
			sayError(e);
		} finally {
			applying = false;
			applyOpen = false;
		}
	}

	// --- what happens to new tags ----------------------------------------------------------
	async function act(call: () => Promise<ValueRules>) {
		try {
			await call();
			await refresh();
		} catch (e) {
			sayError(e);
			await refresh();
		}
	}
	const option = (key: keyof RuleOptions, on: boolean) => act(() => metadataManager.rules.setOptions(field, { [key]: on }));
	const keep = (name: string) => act(() => metadataManager.rules.save(field, { sources: [name], targets: [name] }));

	const FEW_LEFT_OUT = 6;
	let allLeftOut = $state(false);
	const leftOut = $derived(allLeftOut ? rules.left_out : rules.left_out.slice(0, FEW_LEFT_OUT));

	function imported(r: RuleImport) {
		say(`Imported ${count(r.added + r.replaced, 'rule')}.`);
		refresh();
	}
</script>

<div class="grid gap-x-10 gap-y-10 xl:grid-cols-[minmax(0,1fr)_20rem]">
	<div class="min-w-0">
		<div class="mb-5 flex flex-wrap items-center gap-x-6 gap-y-3">
			<p class="max-w-xl min-w-64 flex-1 text-sm text-muted">Rules tidy the {info.plural} of every new book before it reaches the library, and of metadata you fetch.</p>
			{#if lines.length}<button class="btn-primary" onclick={() => add()}><Icon name="plus" size={16} />Add a rule</button>{/if}
		</div>

		{#if rules.options.paused}
			<div class="mb-5 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-card border border-line bg-surface px-4 py-3 text-sm">
				<p class="min-w-48 flex-1">These rules are off: new books keep the {info.plural} they come with.</p>
				<button class="btn-brass min-h-9 py-1.5" onclick={() => option('paused', false)}>Turn on</button>
			</div>
		{/if}
		{#if rules.library.books}
			<div class="mb-5 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-card border border-accent/50 bg-accent/10 px-4 py-3 text-sm">
				<p class="min-w-48 flex-1">{count(rules.library.books, 'book', 'books')} in the library still {rules.library.books === 1 ? 'has' : 'have'} {info.plural} these rules would change.</p>
				<button class="btn-brass min-h-9 py-1.5" onclick={() => (applyOpen = true)}>See and fix…</button>
			</div>
		{/if}

		{#if lines.length > MANY}
			<label class="relative mb-3 block sm:max-w-xs">
				<span class="sr-only">Filter rules</span>
				<Icon name="search" size={16} class="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-subtle" />
				<input class="input pl-9 max-sm:text-base" type="search" placeholder="Filter rules" autocomplete="off" spellcheck="false" bind:value={filter} />
			</label>
		{/if}

		{#if !lines.length}
			<div class="rounded-xl border border-dashed border-line px-6 py-12 text-center">
				<p class="font-serif text-xl text-muted italic">No rules yet.</p>
				<p class="mx-auto mt-2 max-w-md text-sm text-subtle">Merge two {info.plural} and tick “Do this for new books too”, or write one yourself.</p>
				<button class="btn-primary mt-5" onclick={() => add()}><Icon name="plus" size={16} />Add a rule</button>
			</div>
		{:else if !found.length}
			<p class="rounded-xl border border-dashed border-line px-6 py-12 text-center font-serif text-xl text-muted italic">Nothing matches “{filter.trim()}”.</p>
		{:else}
			<RuleLines lines={found.slice(0, shownLines)} query={query} onedit={edit} ondelete={(l) => ((deleting = l), (deleteOpen = true))} />
			{#if found.length > shownLines}
				<button class="btn-ghost mt-2" onclick={() => (shownLines += PAGE)}>Show more ({(found.length - shownLines).toLocaleString()} left)</button>
			{/if}
		{/if}
	</div>

	<aside class="grid content-start gap-8 md:grid-cols-2 xl:grid-cols-1" aria-label="More about rules">
		<RuleTry {field} {rules} />
		{#if field === 'tags'}
			<section aria-labelledby="mr-new">
				<h2 id="mr-new" class="mb-1 font-serif text-xl">Tags no rule knows</h2>
				<Toggle label="Split shop categories" hint="“Fiction / Fantasy / Epic” becomes “Fantasy” and “Epic”." bind:checked={() => !!rules.options.split, (on) => option('split', on)} />
				<Toggle label="Only tags already in use" hint="A tag the library doesn't have yet is left out and listed here." bind:checked={() => !!rules.options.known_only, (on) => option('known_only', on)} />
				{#if rules.left_out.length}
					<div class="mt-3 rounded-card border border-line bg-surface px-3 py-2">
						<div class="flex items-center justify-between gap-2">
							<h3 class="text-xs text-subtle">Left out lately</h3>
							<button type="button" class="btn-ghost -mr-2 min-h-8 px-2 py-0 text-xs" onclick={() => act(() => metadataManager.rules.forgetLeftOut(field))}>Clear list</button>
						</div>
						<ul class="divide-y divide-line/70">
							{#each leftOut as t (t.name)}
								<li class="flex items-center gap-1 py-1">
									<span class="min-w-0 flex-1 text-sm [overflow-wrap:anywhere]">{t.name} <span class="text-xs text-subtle tabular-nums" title="Books that came with it">{t.times}</span></span>
									<button type="button" class="btn-ghost min-h-8 shrink-0 px-2 py-0 text-xs text-accent" aria-label="Keep {t.name} from now on" onclick={() => keep(t.name)}>Keep</button>
									<button type="button" class="btn-ghost min-h-8 shrink-0 px-2 py-0 text-xs" aria-label="Rule for {t.name}" onclick={() => add(t.name)}>Rule…</button>
								</li>
							{/each}
						</ul>
						{#if rules.left_out.length > FEW_LEFT_OUT}
							<button type="button" class="btn-ghost -ml-2 min-h-8 px-2 py-0 text-xs text-accent" onclick={() => (allLeftOut = !allLeftOut)}>{allLeftOut ? 'Show fewer' : `Show all ${rules.left_out.length}`}</button>
						{/if}
					</div>
				{/if}
			</section>
		{/if}
		<RuleFile {field} total={rules.total} ondone={imported} />
	</aside>
</div>

<RuleDialog bind:open={ruleOpen} {field} multi={data.list.multi_target} {names} {...start} ondone={saved} />

<ConfirmDialog bind:open={deleteOpen} title="Delete this rule?" confirmLabel="Delete" danger onconfirm={remove}>
	{#if deleting}
		{@const list = nameList(deleting.sources.map((s) => s.name))}
		<p class="[overflow-wrap:anywhere]">
			{#if deleting.kept}“Only tags already in use” may leave out {list} again.{:else}New books keep {list} again.{/if} Books in the library don't change.
		</p>
	{/if}
</ConfirmDialog>

<ManagerDialog bind:open={applyOpen} eyebrow="Rules" title={`Fix ${count(rules.library.books, 'book')}?`} onsubmit={apply}>
	<ul class="divide-y divide-line/70 text-sm">
		{#each rules.library.changes as c (c.from.join('\n'))}
			<li class="py-2 [overflow-wrap:anywhere]">
				<span class="text-muted">{nameList(c.from, 6)}</span>
				{#if c.to.length}<span class="text-subtle">{c.from.length === 1 ? 'becomes' : 'become'}</span> <span class="font-serif text-lg text-accent">{c.to.join(', ')}</span>{:else}<span class="text-subtle italic">left out</span>{/if}
			</li>
		{/each}
	</ul>
	<p class="mt-3 text-xs text-subtle">You can undo this under History.</p>
	{#snippet footer()}
		<button type="button" class="btn-ghost" disabled={applying} onclick={() => (applyOpen = false)}>Cancel</button>
		<button type="submit" class="btn-primary" disabled={applying}>{applying ? 'Fixing…' : `Fix ${count(rules.library.books, 'book')}`}</button>
	{/snippet}
</ManagerDialog>
