<script lang="ts">
	import { books, type ListContext } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import StarInput from '$lib/components/book/StarInput.svelte';
	import ValueMany from '$lib/components/shelves/ValueMany.svelte';
	import type { RuleColumn } from '$lib/components/shelves/rules';
	import { atLeast, filterParam, isRanged, languageLabel, type Filters, type Range } from '$lib/filters';
	import { session } from '$lib/state/session.svelte';
	import FilterChoices from './FilterChoices.svelte';

	let { filters, context, onchange }: { filters: Filters; context: ListContext; onchange: (next: Filters) => void } = $props();

	const columns = $derived(session.user?.custom_columns ?? []);
	const features = $derived(session.user?.features);
	const personal = $derived(session.loggedIn);
	const set = (change: Partial<Filters>) => onchange({ ...filters, ...change });

	// Strings, so the choices are counted again only when the list or the other filters have changed.
	const list = $derived(JSON.stringify(context));
	const others = (change: Partial<Filters>) => filterParam({ ...filters, ...change }, columns);
	const forTags = $derived(others({ notag: [], ...(filters.allTags ? {} : { tag: [] }) }));
	const forLang = $derived(others({ lang: [] }));
	const forFormat = $derived(others({ format: [] }));
	/** Counts a field's values among the books the other filters leave. */
	const counter = (field: string, inList: string, filter?: string) => (q: string, signal: AbortSignal) =>
		books.values(field, q, { ...(JSON.parse(inList) as ListContext), filter }, { signal });
	const loadTags = $derived(counter('tag', list, forTags));
	const loadLang = $derived(counter('language', list, forLang));
	const loadFormat = $derived(counter('format', list, forFormat));

	const READ = $derived([
		{ value: '' as const, label: 'Any' },
		{ value: 'unread' as const, label: 'Unread' },
		// A Calibre read column has no such state.
		...(features?.reading_status === false ? [] : [{ value: 'reading' as const, label: 'Reading' }]),
		{ value: 'read' as const, label: 'Read##read status' }
	]);
	const MATCH = [
		{ value: false, label: 'Any of' },
		{ value: true, label: 'All of' }
	];
	const NAMES = [
		{ name: 'author' as const, label: 'Author' },
		{ name: 'series' as const, label: 'Series' },
		{ name: 'publisher' as const, label: 'Publisher' }
	];

	// Open from the start when one of its filters is on.
	const inMore = (f: Filters) =>
		!!(f.author.length || f.series.length || f.publisher.length || f.shelf || f.about || f.added || f.files) ||
		[...f.pages, ...f.year].some(Boolean) ||
		Object.keys(f.columns).length > 0;
	// svelte-ignore state_referenced_locally
	let more = $state(inMore(filters));

	function setColumn(column: RuleColumn, values: string[]) {
		const { [`cc_${column.id}`]: _old, ...others } = filters.columns;
		const kept = values.filter((v) => v && v !== '..');
		set({ columns: kept.length ? { ...others, [`cc_${column.id}`]: kept } : others });
	}
	function setRange(name: 'pages' | 'year', end: 0 | 1, value: string) {
		const next: Range = [...filters[name]];
		next[end] = value.replace(/\D/g, '').slice(0, name === 'year' ? 4 : 6);
		set({ [name]: next });
	}

	// Typing waits for a pause; leaving the box or Enter does not.
	let timer: ReturnType<typeof setTimeout> | undefined;
	let waiting: (() => void) | undefined;
	function later(run: () => void) {
		clearTimeout(timer);
		waiting = run;
		timer = setTimeout(flush, 600);
	}
	function flush() {
		clearTimeout(timer);
		const run = waiting;
		waiting = undefined;
		run?.();
	}
	$effect(() => () => clearTimeout(timer));
	const onEnter = (e: KeyboardEvent) => e.key === 'Enter' && flush();
</script>

{#snippet box(label: string, value: string, change: (value: string) => void, extra: Record<string, unknown> = {})}
	<label class="block min-w-0 text-sm text-muted">
		{label}
		<input
			class="input mt-1 max-sm:text-base"
			autocomplete="off"
			{value}
			oninput={(e) => {
				const text = e.currentTarget.value;
				later(() => change(text));
			}}
			onblur={flush}
			onkeydown={onEnter}
			{...extra}
		/>
	</label>
{/snippet}

{#snippet dropdown(label: string, value: string, options: { value: string; label: string }[], change: (value: string) => void)}
	<label class="block min-w-0 text-sm text-muted">
		{label}
		<select class="input mt-1 max-sm:text-base" {value} onchange={(e) => change(e.currentTarget.value)}>
			{#each options as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
		</select>
	</label>
{/snippet}

{#snippet pick(label: string, field: string, values: string[], change: (values: string[]) => void, without: Partial<Filters>, fixed?: string[])}
	<div class="min-w-0">
		<p class="mb-1 text-sm text-muted">{label}</p>
		<ValueMany {field} {label} name={label} {fixed} free={false} load={counter(field, list, others(without))} {values} onchange={change} />
	</div>
{/snippet}

<div class="divide-y divide-line px-5">
	{#if personal}
		<section class="py-5">
			<h3 class="mb-2.5 text-sm font-medium" id="filter-read">Read status</h3>
			<div class="flex rounded-xl border border-line bg-surface-2 p-0.5" role="group" aria-labelledby="filter-read">
				{#each READ as o (o.value)}
					<button
						type="button"
						class="min-h-9 flex-1 rounded-[0.6rem] px-2 text-sm text-muted transition-colors hover:text-fg aria-pressed:bg-accent aria-pressed:font-medium aria-pressed:text-accent-fg"
						aria-pressed={filters.read === o.value}
						onclick={() => set({ read: o.value })}>{o.label}</button
					>
				{/each}
			</div>
		</section>
	{/if}

	<section class="py-5">
		<div class="flex items-center justify-between gap-3">
			<h3 class="text-sm font-medium">Rating</h3>
			<button
				type="button"
				class="min-h-9 rounded-full border border-line bg-surface-2 px-3 text-sm hover:border-accent aria-pressed:border-accent aria-pressed:bg-accent aria-pressed:font-medium aria-pressed:text-accent-fg"
				aria-pressed={filters.unrated}
				onclick={() => set({ unrated: !filters.unrated, stars: 0 })}>Not rated</button
			>
		</div>
		<div class="mt-1 -ml-1 flex flex-wrap items-center gap-x-3">
			<StarInput
				label="Rating"
				rating={filters.stars * 2}
				describe={(value) => (value ? atLeast(value / 2) : 'Any')}
				clears
				onrate={(rating) => set({ stars: (rating ?? 0) / 2, unrated: false })}
			/>
			{#if filters.stars}<span class="text-sm text-muted">{atLeast(filters.stars)}</span>{/if}
		</div>
	</section>

	<section class="py-5">
		<div class="mb-3 flex items-center justify-between gap-3">
			<h3 class="text-sm font-medium">Tags</h3>
			<div class="flex rounded-xl border border-line bg-surface-2 p-0.5" role="group" aria-label="Books need any or all of the tags">
				{#each MATCH as o (o.value)}
					<button
						type="button"
						class="min-h-8 rounded-[0.6rem] px-2.5 text-xs whitespace-nowrap text-muted hover:text-fg aria-pressed:bg-accent aria-pressed:font-medium aria-pressed:text-accent-fg"
						aria-pressed={filters.allTags === o.value}
						onclick={() => set({ allTags: o.value })}>{o.label}</button
					>
				{/each}
			</div>
		</div>
		<FilterChoices
			label="Tags"
			find="Find a tag"
			load={loadTags}
			chosen={filters.tag}
			excluded={filters.notag}
			onchange={(tag, notag) => set({ tag, notag })}
		/>
		<p class="mt-2.5 text-xs text-subtle">Tap once to include a tag, twice to leave it out.</p>
	</section>

	<section class="py-5">
		<h3 class="mb-2.5 text-sm font-medium">Language</h3>
		<FilterChoices label="Language" load={loadLang} chosen={filters.lang} names={languageLabel} onchange={(lang) => set({ lang })} />
	</section>

	<section class="py-5">
		<h3 class="mb-2.5 text-sm font-medium">Format</h3>
		<FilterChoices label="Format" load={loadFormat} chosen={filters.format} onchange={(format) => set({ format })} />
	</section>

	<section class="py-3">
		<button type="button" class="flex min-h-11 w-full items-center justify-between text-sm font-medium" aria-expanded={more} onclick={() => (more = !more)}>
			More filters<Icon name="chevron_down" size={18} class="text-muted transition-transform {more ? 'rotate-180' : ''}" />
		</button>
		{#if more}
			<div class="grid gap-4 pt-2 pb-4">
				{#each NAMES as { name, label } (name)}
					{@render pick(label, name, filters[name], (v) => set({ [name]: v }), { [name]: [] })}
				{/each}
				{#if features?.page_counts}
					<div class="grid grid-cols-2 gap-3">
						{@render box('Pages from', filters.pages[0], (v) => setRange('pages', 0, v), { inputmode: 'numeric' })}
						{@render box('Pages to', filters.pages[1], (v) => setRange('pages', 1, v), { inputmode: 'numeric' })}
					</div>
				{/if}
				<div class="grid grid-cols-2 gap-3">
					{@render box('Published from', filters.year[0], (v) => setRange('year', 0, v), { inputmode: 'numeric', placeholder: 'Year', maxlength: 4 })}
					{@render box('Published to', filters.year[1], (v) => setRange('year', 1, v), { inputmode: 'numeric', placeholder: 'Year', maxlength: 4 })}
				</div>
				{@render dropdown('Added', filters.added, [
					{ value: '', label: 'Any time' },
					{ value: '7', label: 'In the last 7 days' },
					{ value: '30', label: 'In the last 30 days' },
					{ value: '365', label: 'In the last year' }
				], (added) => set({ added }))}
				{#if session.shelves.length || filters.shelf}
					{@render dropdown('Shelf', filters.shelf, [
						{ value: '', label: 'Any or none' },
						...session.shelves.map((s) => ({ value: String(s.id), label: s.name }))
					], (shelf) => set({ shelf }))}
				{/if}
				{@render dropdown('Files', filters.files, [
					{ value: '', label: 'With or without' },
					{ value: 'some', label: 'With files' },
					{ value: 'none', label: 'Without files' }
				], (files) => set({ files: files as Filters['files'] }))}
				{@render box('Words in the description', filters.about, (about) => set({ about }))}
				{#each columns as c (c.id)}
					{@const name = `cc_${c.id}`}
					{@const values = filters.columns[name] ?? []}
					{#if c.datatype === 'bool'}
						{@render dropdown(c.name, values[0] ?? '', [
							{ value: '', label: 'Any' },
							{ value: '1', label: 'Yes' },
							{ value: '0', label: 'No' }
						], (v) => setColumn(c, [v]))}
					{:else if c.datatype === 'rating'}
						{@render dropdown(c.name, values[0] ?? '', [
							{ value: '', label: 'Any' },
							...Array.from({ length: 10 }, (_, i) => (i + 1) / 2).map((n) => ({ value: String(n), label: atLeast(n) }))
						], (v) => setColumn(c, [v]))}
					{:else if isRanged(c)}
						{@const [from = '', to = ''] = (values[0] ?? '').split('..')}
						{@const kind = c.datatype === 'datetime' ? { type: 'date' } : { inputmode: 'decimal' }}
						<div class="grid grid-cols-2 gap-3">
							{@render box(`${c.name} from`, from, (v) => setColumn(c, [`${v.trim()}..${to}`]), kind)}
							{@render box(`${c.name} to`, to, (v) => setColumn(c, [`${from}..${v.trim()}`]), kind)}
						</div>
					{:else if c.datatype === 'text' || (c.datatype === 'enumeration' && c.enum_values?.length)}
						{@const { [name]: _own, ...others } = filters.columns}
						{@render pick(c.name, name, values, (v) => setColumn(c, v), { columns: others }, c.datatype === 'text' ? undefined : c.enum_values)}
					{:else}
						{@render box(c.name, values[0] ?? '', (v) => setColumn(c, [v.trim()]))}
					{/if}
				{/each}
			</div>
		{/if}
	</section>
</div>
