<script lang="ts">
	import { untrack } from 'svelte';
	import { shelves, type RuleValues } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { isExact } from './rules';
	import { inSentence } from '$lib/i18n';

	type Item = { value: string; label: string; count: number | null };

	// A text box with the library's own values suggested below it: magic shelf rules, the book
	// edit page, the book table and both bulk editors. Any text is allowed: "contains" rules often want part of a name.
	let {
		field,
		load = (q, signal) => shelves.magic.values(field, q, { signal, all }),
		label,
		name = 'Value',
		id,
		class: cls = 'input',
		rootClass = 'relative',
		placeholder,
		all = false,
		addAll = true,
		enterSaves = false,
		onkey,
		operator,
		value,
		onchange,
		fixed,
		chosen,
		onchoose,
		onenter,
		onleave,
		free = true,
		blocked
	}: {
		field: string;
		/** Where the values come from: the whole library, unless it says otherwise. */
		load?: (q: string, signal: AbortSignal) => Promise<RuleValues>;
		label: string;
		/** What screen readers call the box. */
		name?: string;
		/** For a <label for>, which then names the box in place of `name`. */
		id?: string;
		class?: string;
		/** The list hangs below the nearest positioned element (this box, unless it says otherwise),
		 *  or below the nearest one marked data-suggest-anchor. */
		rootClass?: string;
		placeholder?: string;
		/** Languages: offer the ones no book has yet too. */
		all?: boolean;
		/** Several: offer to take every match at once. */
		addAll?: boolean;
		/** Enter with nothing highlighted is left to the form around it. */
		enterSaves?: boolean;
		/** Sees each key first; preventDefault() keeps it from the list. */
		onkey?: (e: KeyboardEvent, items: Item[]) => void;
		operator: string;
		value: string;
		onchange: (value: string) => void;
		/** Offer these and not the library's values. */
		fixed?: string[];
		/** Picking several (ValueMany): the ones picked. The box then only searches. */
		chosen?: string[];
		/** Several: add or take away these values. */
		onchoose?: (items: Item[]) => void;
		/** Several: Enter with nothing highlighted. */
		onenter?: (items: Item[]) => void;
		onleave?: (items: Item[]) => void;
		/** Whether text that is on no list may be used. */
		free?: boolean;
		/** Why a value can't be picked here; it is listed with this beside it. */
		blocked?: (value: string) => string | undefined;
	} = $props();

	const listId = $props.id();
	let open = $state(false);
	// Until you type, an "is" rule offers everything: its own value would hide the alternatives.
	let typed = $state(false);
	let active = $state(-1);
	let result = $state<{ q: string; total: number; items: Item[] } | null>(null);
	let failed = $state(false);
	let list = $state<HTMLElement>();

	const q = $derived(chosen || typed || !isExact(operator) ? value.trim() : '');
	const items = $derived(result?.items ?? []);
	const noun = $derived(inSentence(label));
	const picked = $derived(new Set(chosen?.map((v) => v.toLowerCase())));
	const isPicked = (item: Item) => picked.has(item.value.toLowerCase());
	const unpicked = $derived(items.filter((i) => !isPicked(i) && !blocked?.(i.value)));

	$effect(() => {
		if (!open) return;
		const term = q;
		if (fixed) {
			const found = fixed.filter((v) => v.toLowerCase().includes(term.toLowerCase()));
			result = { q: term, total: found.length, items: found.map((v) => ({ value: v, label: v, count: null })) };
			active = -1;
			return;
		}
		const ctrl = new AbortController();
		const timer = setTimeout(
			() =>
				load(term, ctrl.signal)
					.then((res) => {
						// 0 books: a language that is only offered, not one the library has.
						result = { ...res, items: res.items.map((i) => ({ ...i, count: i.count || null })), q: term };
						failed = false;
						active = -1;
					})
					.catch(() => {
						if (!ctrl.signal.aborted) failed = true;
					}),
			untrack(() => result) ? 150 : 0
		);
		return () => {
			clearTimeout(timer);
			ctrl.abort();
		};
	});

	const status = $derived.by(() => {
		if (failed) return 'Suggestions didn’t load. You can still type a value.';
		if (!result) return 'Looking through your library…';
		const n = result.total.toLocaleString();
		if (!result.total) {
			if (!result.q) return 'Your library has none of these yet.';
			if (all) return `No language matches “${result.q}”.`;
			return `Nothing in your library matches “${result.q}”.${chosen && free ? ' Enter adds it anyway.' : ''}`;
		}
		if (result.q && (operator === 'contains' || operator === 'not_contains'))
			return `“${result.q}” covers ${result.total === 1 ? 'this one' : `these ${n}`}. Keep it, or pick one.`;
		if (result.total > items.length) return `Showing ${items.length} of ${n}. Type to narrow them down.`;
		return '';
	});

	function show() {
		if (open) return;
		typed = false;
		active = -1;
		open = true;
	}

	function pick(item: Item) {
		if (blocked?.(item.value) && !isPicked(item)) return;
		if (chosen) return onchoose?.([item]); // stays open for the next one
		onchange(item.value);
		open = false;
	}

	function move(to: number) {
		active = (to + items.length) % items.length;
		list?.children[active]?.scrollIntoView({ block: 'nearest' });
	}

	/** Puts the list in the top layer, under its field or above it where there is more room: a
	 *  scrolling table or dialog would cut it off. */
	function hang(node: HTMLElement) {
		if (!node.showPopover) return; // older browsers: the classes place it
		let anchor = node.closest<HTMLElement>('[data-suggest-anchor]');
		for (let el = node.parentElement; !anchor && el; el = el.parentElement)
			if (getComputedStyle(el).position !== 'static') anchor = el;
		if (!anchor) return;
		const around = anchor;
		function place() {
			const box = around.getBoundingClientRect();
			const width = Math.min(Math.max(box.width, 224), innerWidth - 16);
			const height = node.offsetHeight;
			const below = (visualViewport?.height ?? innerHeight) - box.bottom - 4;
			const top = below < height && box.top - 4 > below ? box.top - 4 - height : box.bottom + 4;
			Object.assign(node.style, {
				inset: 'auto',
				margin: '0',
				width: `${width}px`,
				left: `${Math.max(8, Math.min(box.left, innerWidth - width - 8)) + scrollX}px`,
				top: `${top + scrollY}px`
			});
		}
		node.showPopover();
		place();
		const sizes = new ResizeObserver(place);
		sizes.observe(node);
		sizes.observe(around);
		addEventListener('scroll', place, true);
		addEventListener('resize', place);
		return {
			destroy() {
				sizes.disconnect();
				removeEventListener('scroll', place, true);
				removeEventListener('resize', place);
			}
		};
	}

	function onkeydown(e: KeyboardEvent) {
		if (e.isComposing) return;
		onkey?.(e, items);
		if (e.defaultPrevented) return;
		if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
			e.preventDefault();
			if (!open) show();
			else if (items.length) move(e.key === 'ArrowDown' ? active + 1 : active < 0 ? -1 : active - 1);
		} else if (e.key === 'Enter' && enterSaves && !items[active]) {
			open = false;
		} else if (e.key === 'Enter' && (open || (chosen && value.trim()))) {
			// Never saves the shelf while the list is open.
			e.preventDefault();
			if (open && items[active] && !e.ctrlKey && !e.metaKey) pick(items[active]);
			else if (chosen && value.trim()) onenter?.(items);
			else open = false;
		} else if (e.key === 'Escape' && open) {
			e.preventDefault();
			e.stopPropagation();
			open = false;
			if (chosen) onchange('');
		}
	}
</script>

<div class="value-search {rootClass}">
	<input
		{id}
		class={cls}
		role="combobox"
		aria-label={id ? undefined : name}
		aria-autocomplete="list"
		aria-expanded={open}
		aria-controls={listId}
		aria-activedescendant={open && active >= 0 ? `${listId}-${active}` : undefined}
		autocomplete="off"
		autocapitalize="none"
		spellcheck="false"
		placeholder={placeholder ?? (chosen ? `Search to add ${chosen.length ? 'more' : 'one or more'}` : `Search or type a ${noun}`)}
		{value}
		oninput={(e) => {
			show();
			typed = true;
			active = -1; // Enter must not take what the last list had highlighted
			onchange(e.currentTarget.value);
		}}
		onfocus={show}
		onclick={show}
		onblur={() => {
			open = false;
			onleave?.(items);
		}}
		{onkeydown}
	/>
	{#if open}
		<!-- mousedown would take the focus, and with it the list, away before the click. -->
		<!-- With nothing to pick, clicks go through to what it covers, such as a save button. -->
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div
			popover="manual"
			use:hang
			class="absolute inset-x-0 top-full z-30 mt-1 overflow-hidden rounded-xl border border-line bg-surface p-0 text-left text-fg shadow-card {items.length ? '' : 'pointer-events-none'}"
			onmousedown={(e) => e.preventDefault()}
		>
			<ul
				bind:this={list}
				id={listId}
				role="listbox"
				aria-multiselectable={!!chosen}
				aria-label="{label} values in your library"
				class="thin-scroll max-h-64 overflow-y-auto {items.length ? 'py-1' : ''}"
			>
				{#each items as item, i (item.value)}
					{@const why = isPicked(item) ? undefined : blocked?.(item.value)}
					<!-- The keyboard works from the input (aria-activedescendant). -->
					<!-- svelte-ignore a11y_click_events_have_key_events -->
					<li
						id="{listId}-{i}"
						role="option"
						aria-selected={chosen ? isPicked(item) : i === active}
						aria-disabled={why ? true : undefined}
						class="mx-1 flex min-h-10 {why ? 'cursor-default text-subtle' : 'cursor-pointer'} items-center gap-3 rounded-lg px-3 py-1.5 text-sm {i === active
							? 'bg-surface-2'
							: ''} {chosen ? (isPicked(item) ? 'text-accent' : '') : item.value === value ? 'text-accent' : ''}"
						onmousemove={() => (active = i)}
						onclick={() => pick(item)}
					>
						{#if chosen}
							<span class="grid size-4 shrink-0 place-items-center">{#if isPicked(item)}<Icon name="check" size={15} />{/if}</span>
						{/if}
						<span class="min-w-0 flex-1 break-words">{item.label}</span>
						{#if why}
							<span class="shrink-0 text-xs">{why}</span>
						{:else if item.count !== null}
							<span class="shrink-0 text-xs text-subtle tabular-nums">{item.count.toLocaleString()}</span>
						{/if}
					</li>
				{/each}
			</ul>
			{#if chosen && addAll && result?.q && result.total === items.length && unpicked.length > 1}
				<div class="border-t border-line p-1">
					<button type="button" tabindex="-1" class="btn-ghost min-h-9 w-full justify-start px-3 text-xs" onclick={() => onchoose?.(unpicked)}>
						<Icon name="plus" size={14} /> Add all {unpicked.length} that match “{result.q}”
					</button>
				</div>
			{/if}
			{#if status}
				<p class="px-4 py-2 text-xs text-muted {items.length ? 'border-t border-line' : ''}" role="status">{status}</p>
			{/if}
		</div>
	{/if}
</div>
