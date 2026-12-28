<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import { TINT_NAMES, lineIconValue, parseLineIcon } from '$lib/shelf-icon';
	import LineIcon from './LineIcon.svelte';
	import { LINE_ICONS } from './line-icons';
	import { asEmoji, iconLabel, loadEmoji, searchEmoji, searchLineIcons, type EmojiData } from './emoji';

	// Picks a magic shelf icon: a Night Shelf line icon (optionally tinted) or any emoji.
	// `value` is what the API stores: the emoji itself, or "ns:<id>[:<tint>]".
	// The panel only; the form shows the current icon and opens it (IconButton).
	let { value = $bindable('🪄'), onclose }: { value?: string; onclose: () => void } = $props();

	const parsedLine = $derived(parseLineIcon(value));
	// Line icons first unless the shelf already wears a chosen emoji.
	const startOnEmoji = !parseLineIcon(value) && !!value && value !== '🪄';
	let tab = $state<'line' | 'emoji'>(startOnEmoji ? 'emoji' : 'line');
	let query = $state('');
	let tint = $state<string | null>(parseLineIcon(value)?.tint ?? null);
	let emoji = $state<EmojiData | null>(null);
	let emojiError = $state('');
	let activeGroup = $state<number | null>(null);
	let searchBox = $state<HTMLInputElement>();
	let scroller = $state<HTMLDivElement>();

	const LINE_GROUPS = [...new Set(LINE_ICONS.map((i) => i.group))];
	const lineResults = $derived(searchLineIcons(LINE_ICONS, query));
	const emojiResults = $derived(emoji && query.trim() ? searchEmoji(emoji.emoji, query) : []);
	const pasted = $derived(asEmoji(query));

	const currentLabel = $derived(iconLabel(value, emoji));

	$effect(() => {
		if (tab === 'emoji') ensureEmoji();
	});
	$effect(() => {
		searchBox?.focus({ preventScroll: true });
	});

	function ensureEmoji() {
		if (emoji || emojiError) return;
		loadEmoji().then(
			(d) => (emoji = d),
			() => (emojiError = 'The emoji list could not be loaded. Paste an emoji into the search box instead.')
		);
	}

	function showTab(t: 'line' | 'emoji') {
		tab = t;
		activeGroup = null;
		scroller?.scrollTo({ top: 0 });
		if (t === 'emoji') ensureEmoji();
		searchBox?.focus();
	}

	function pickLine(id: string) {
		value = lineIconValue(id, tint);
	}

	function setTint(t: string | null) {
		tint = t;
		if (parsedLine) value = lineIconValue(parsedLine.icon.id, t);
	}

	function pickEmoji(char: string) {
		value = char;
	}

	function jumpTo(group: number) {
		query = '';
		activeGroup = group;
		queueMicrotask(() => {
			const el = scroller?.querySelector<HTMLElement>(`[data-group="${group}"]`);
			if (el && scroller) scroller.scrollTo({ top: el.offsetTop - scroller.offsetTop, behavior: 'smooth' });
		});
	}

	function onkeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') {
			e.preventDefault();
			onclose();
		} else if (e.key === 'Enter') {
			// Enter in the search box picks the first result instead of submitting the form.
			e.preventDefault();
			if (tab === 'emoji' && pasted) pickEmoji(pasted);
			else if (tab === 'emoji' && emojiResults[0]) pickEmoji(emojiResults[0].char);
			else if (tab === 'line' && lineResults[0]) pickLine(lineResults[0].id);
		}
	}
</script>

<div
	id="icon-picker-panel"
	class="overflow-hidden rounded-xl border border-line bg-surface shadow-[var(--cwa-shadow)]"
	role="group"
	aria-label="Choose an icon"
>
	<div class="flex flex-wrap items-center gap-2 border-b border-line px-3 pt-3 pb-2">
		<div class="inline-flex rounded-full border border-line p-0.5" role="tablist" aria-label="Icon style">
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'line'}
				class="rounded-full px-3 py-1 text-xs font-medium {tab === 'line' ? 'bg-accent text-accent-fg' : 'text-muted hover:text-fg'}"
				onclick={() => showTab('line')}>Night Shelf icons</button
			>
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'emoji'}
				class="rounded-full px-3 py-1 text-xs font-medium {tab === 'emoji' ? 'bg-accent text-accent-fg' : 'text-muted hover:text-fg'}"
				onclick={() => showTab('emoji')}>Emoji</button
			>
		</div>
		<label class="relative min-w-40 flex-1">
			<span class="sr-only">Search icons</span>
			<Icon name="search" size={14} class="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-subtle" />
			<input
				bind:this={searchBox}
				bind:value={query}
				{onkeydown}
				class="input min-h-8 py-1 pl-8 text-sm"
				placeholder={tab === 'line' ? 'Search: fantasy, moon, coffee…' : 'Search every emoji, or paste one'}
				autocomplete="off"
				spellcheck="false"
			/>
		</label>
	</div>

	{#if tab === 'line'}
		<div class="flex flex-wrap items-center gap-1.5 border-b border-line px-3 py-2" role="radiogroup" aria-label="Tint">
			<span class="mr-1 text-xs text-subtle">Tint</span>
			<button
				type="button"
				role="radio"
				aria-checked={tint === null}
				aria-label="Text colour"
				title="Text colour"
				class="grid size-6 place-items-center rounded-full border-2 {tint === null ? 'border-accent' : 'border-transparent'}"
				onclick={() => setTint(null)}><span class="size-4 rounded-full bg-fg"></span></button
			>
			{#each TINT_NAMES as t (t)}
				<button
					type="button"
					role="radio"
					aria-checked={tint === t}
					aria-label={t}
					title={t}
					class="grid size-6 place-items-center rounded-full border-2 {tint === t ? 'border-accent' : 'border-transparent'}"
					onclick={() => setTint(t)}><span class="size-4 rounded-full" style="background:var(--cwa-tint-{t})"></span></button
				>
			{/each}
		</div>
	{:else if emoji && !query.trim()}
		<div class="flex gap-0.5 overflow-x-auto border-b border-line px-2 py-1.5" aria-label="Emoji categories">
			{#each emoji.groups as g (g.id)}
				<button
					type="button"
					class="grid size-8 shrink-0 place-items-center rounded-lg text-lg {activeGroup === g.id
						? 'bg-accent/15'
						: 'opacity-70 hover:bg-surface-2 hover:opacity-100'}"
					title={g.label}
					aria-label="Jump to {g.label}"
					onclick={() => jumpTo(g.id)}>{g.char}</button
				>
			{/each}
		</div>
	{/if}

	<div bind:this={scroller} class="relative max-h-80 overflow-y-auto overscroll-contain px-3 pb-3">
		{#if tab === 'line'}
			{#if !lineResults.length}
				<p class="py-8 text-center text-sm text-muted">No icon matches “{query}”. Try the emoji tab.</p>
			{/if}
			{#each LINE_GROUPS as group (group)}
				{@const items = lineResults.filter((i) => i.group === group)}
				{#if items.length}
					<h4 class="eyebrow sticky top-0 z-10 bg-surface pt-3 pb-1.5">{group}</h4>
					<div class="grid grid-cols-[repeat(auto-fill,minmax(2.75rem,1fr))] gap-1">
						{#each items as i (i.id)}
							{@const selected = parsedLine?.icon.id === i.id}
							<button
								type="button"
								class="grid aspect-square place-items-center rounded-lg border transition-colors {selected
									? 'border-accent bg-accent/15'
									: 'border-transparent text-fg hover:border-line hover:bg-surface-2'}"
								title={i.label}
								aria-label={i.label}
								aria-pressed={selected}
								onclick={() => pickLine(i.id)}
							>
								<LineIcon icon={i} {tint} size={24} />
							</button>
						{/each}
					</div>
				{/if}
			{/each}
		{:else if emojiError}
			<p class="py-6 text-center text-sm text-danger">{emojiError}</p>
		{:else if !emoji}
			<p class="py-8 text-center text-sm text-muted">Fetching every emoji…</p>
		{:else}
			{#if pasted}
				<button type="button" class="btn-outline mt-3 flex min-h-9 w-full justify-center gap-2" onclick={() => pickEmoji(pasted)}>
					Use <span class="text-xl leading-none">{pasted}</span>
				</button>
			{/if}
			{#if query.trim()}
				{#if !emojiResults.length && !pasted}
					<p class="py-8 text-center text-sm text-muted">No emoji matches “{query}”.</p>
				{:else}
					<h4 class="eyebrow sticky top-0 z-10 bg-surface pt-3 pb-1.5">{emojiResults.length} found</h4>
					{@render grid(emojiResults)}
				{/if}
			{:else}
				{#each emoji.groups as g (g.id)}
					<h4 class="eyebrow sticky top-0 z-10 bg-surface pt-3 pb-1.5" data-group={g.id}>{g.label}</h4>
					{@render grid(emoji.emoji.filter((e) => e.group === g.id))}
				{/each}
			{/if}
		{/if}
	</div>

	<div class="flex items-center justify-between gap-2 border-t border-line px-3 py-2 text-xs text-subtle">
		<span class="flex min-w-0 items-center gap-2">
			<MagicShelfIcon icon={value} size={18} />
			<span class="truncate">{currentLabel}</span>
		</span>
		<button type="button" class="btn-ghost min-h-8 px-3 py-1 text-xs" onclick={onclose}>Done</button>
	</div>
</div>

{#snippet grid(list: { char: string; label: string }[])}
	<div class="grid grid-cols-[repeat(auto-fill,minmax(2.5rem,1fr))] gap-0.5">
		{#each list as e (e.char)}
			<button
				type="button"
				class="grid aspect-square place-items-center rounded-lg border text-2xl leading-none {value === e.char
					? 'border-accent bg-accent/15'
					: 'border-transparent hover:bg-surface-2'}"
				title={e.label}
				aria-label={e.label}
				aria-pressed={value === e.char}
				onclick={() => pickEmoji(e.char)}>{e.char}</button
			>
		{/each}
	</div>
{/snippet}
