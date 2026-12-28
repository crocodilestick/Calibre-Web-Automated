<script lang="ts">
	import { untrack, type Snippet } from 'svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import type { ListContext, MagicShelfRule } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { NO_FILTERS, filterChips, toRules, withFilters, type Filters } from '$lib/filters';
	import { session } from '$lib/state/session.svelte';
	import FilterPanel from './FilterPanel.svelte';
	import { PANEL_ID, panel } from './panel.svelte';

	// A book list with its active filters above it and the Filter panel beside it: a column on
	// wide screens, a drawer on tablets, the whole screen on phones.
	let {
		filters,
		total,
		context = {},
		saved = [],
		children
	}: {
		/** What the address says. */
		filters: Filters;
		total: number;
		context?: ListContext;
		/** Rules that stand for the page itself when the filters become a magic shelf; null: they can't. */
		saved?: MagicShelfRule[] | null;
		children: Snippet;
	} = $props();

	const columns = $derived(session.user?.custom_columns);

	// Taps go on from the last tap, not from the address, which only follows once the books are here.
	// svelte-ignore state_referenced_locally
	let current = $state.raw(filters);
	let busy = $state(false);
	let run = 0;
	/** Choices made in one go are one step back. */
	let stepped = false;
	$effect.pre(() => {
		const address = filters;
		untrack(() => {
			if (!busy) current = address;
		});
	});

	async function apply(next: Filters, together = false) {
		const mine = ++run;
		current = next;
		busy = true;
		const replaceState = together && stepped;
		if (together) stepped = true;
		try {
			await goto(withFilters(page.url, next), { keepFocus: true, noScroll: true, replaceState });
		} finally {
			if (mine === run) {
				busy = false;
				current = filters;
			}
		}
	}

	const chips = $derived(filterChips(current, columns, session.shelves));
	const shelfHref = $derived.by(() => {
		const rules = saved && session.loggedIn ? toRules(current, columns) : null;
		if (!rules || !saved) return null;
		return `${base}/magic-shelves/new?rules=${encodeURIComponent(JSON.stringify({ ...rules, rules: [...saved, ...rules.rules] }))}`;
	});

	const wide = new MediaQuery('(min-width: 80rem)');
	let dialog = $state<HTMLDialogElement>();
	$effect(() => {
		if (dialog && !dialog.open) dialog.showModal();
	});
	$effect(() => {
		if (!panel.open) stepped = false;
	});
	$effect(() => () => void (panel.open = false));

	// The on-screen keyboard shrinks the visible screen, not the dialog: follow what is visible.
	$effect(() => {
		const [vv, el] = [window.visualViewport, dialog];
		if (!vv || !el) return;
		const fit = () => {
			const zoomed = vv.scale > 1.01;
			el.style.setProperty('--visible-top', zoomed ? '0px' : `${vv.offsetTop}px`);
			el.style.setProperty('--visible-height', zoomed ? '100dvh' : `${vv.height}px`);
		};
		fit();
		vv.addEventListener('resize', fit);
		vv.addEventListener('scroll', fit);
		return () => {
			vv.removeEventListener('resize', fit);
			vv.removeEventListener('scroll', fit);
		};
	});
</script>

{#snippet contents()}
	<header class="flex shrink-0 items-center justify-between border-b border-line py-2 pr-2 pl-5">
		<h2 class="font-serif text-3xl">Filter</h2>
		<button type="button" class="btn-ghost size-11 px-0" aria-label="Close filters" onclick={() => (panel.open = false)}><Icon name="x" /></button>
	</header>
	<div class="thin-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain">
		<FilterPanel filters={current} {context} onchange={(next) => apply(next, true)} />
	</div>
	<footer class="flex shrink-0 gap-2 border-t border-line px-5 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
		<button type="button" class="btn-outline min-h-11" disabled={!chips.length} onclick={() => apply(NO_FILTERS, true)}>Clear</button>
		{#if !wide.current}
			<button type="button" class="btn-primary min-h-11 flex-1 {busy ? 'opacity-70' : ''}" aria-live="polite" onclick={() => (panel.open = false)}>
				{total === 1 ? 'Show 1 book' : `Show ${total.toLocaleString()} books`}
			</button>
		{/if}
	</footer>
{/snippet}

{#if chips.length}
	<div class="-mt-3 mb-6 flex flex-wrap items-center gap-x-2 gap-y-1.5">
		<ul class="contents" aria-label="Active filters">
			{#each chips as chip (chip.key)}
				<li class="min-w-0 max-w-full">
					<button
						type="button"
						class="inline-flex min-h-9 max-w-full items-center gap-1.5 rounded-full border bg-surface-2 px-3 py-1 text-left text-sm transition-colors {chip.negated
							? 'border-danger/60 text-danger'
							: 'border-line hover:border-accent'}"
						onclick={() => apply(chip.without)}
					>
						<span class="sr-only">{chip.negated ? 'Take off the filter without' : 'Take off the filter'}</span>
						<span class="min-w-0 [overflow-wrap:anywhere] {chip.negated ? 'line-through' : ''}">{chip.text}</span>
						<Icon name="x" size={14} class="shrink-0 opacity-70" />
					</button>
				</li>
			{/each}
		</ul>
		<button type="button" class="min-h-9 px-1.5 text-sm text-accent hover:underline" onclick={() => apply(NO_FILTERS)}>Clear all</button>
		{#if shelfHref}<a class="inline-flex min-h-9 items-center px-1.5 text-sm text-accent hover:underline" href={shelfHref}>Save as magic shelf</a>{/if}
	</div>
{/if}

<div class={panel.open && wide.current ? 'grid grid-cols-[minmax(0,1fr)_22rem] items-start gap-8' : ''}>
	<div class="min-w-0">{@render children()}</div>
	{#if panel.open && wide.current}
		<aside id={PANEL_ID} aria-label="Filter" class="sticky top-20 flex h-[calc(100dvh-9.5rem)] flex-col overflow-hidden rounded-card border border-line bg-surface">
			{@render contents()}
		</aside>
	{:else if panel.open}
		<!-- A click on the backdrop lands on the dialog itself. -->
		<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
		<dialog
			bind:this={dialog}
			id={PANEL_ID}
			aria-label="Filter"
			class="m-0 ml-auto max-h-none w-full max-w-none flex-col bg-surface p-0 text-fg backdrop:bg-black/55 open:flex max-sm:top-[var(--visible-top,0px)] max-sm:h-[var(--visible-height,100dvh)] sm:h-dvh sm:w-[24rem] sm:border-l sm:border-line"
			onclose={() => (panel.open = false)}
			onclick={(e) => e.target === dialog && (panel.open = false)}
		>
			{@render contents()}
		</dialog>
	{/if}
</div>
