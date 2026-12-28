<script lang="ts">
	// Top-bar library switcher: which library the lists, search and browse pages show in this
	// browser. Hidden when there is nothing to choose.
	import Icon from '$lib/components/Icon.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import type { LibraryChoice } from '$api';
	import { libraryLabel, switchLibrary } from '$lib/state/library';
	import { session } from '$lib/state/session.svelte';

	let open = $state(false);
	let busy = $state(false);
	let root: HTMLElement | undefined = $state();

	const libraries = $derived(session.menuLibraries);
	const current = $derived(session.library);
	const home = $derived(session.user?.default_library ?? null);
	const label = $derived(current ? libraryLabel(current) : session.everyBook);

	type Option = { id: number | null; label: string; icon: string | null; locked?: boolean };
	const option = (l: LibraryChoice): Option => ({ id: l.id, label: libraryLabel(l), icon: l.icon, locked: l.is_private });
	const groups = $derived(
		[
			{ title: '', options: [...libraries.filter((l) => l.kind === 'own').map(option), { id: null, label: session.everyBook, icon: null }] },
			{ title: 'Shared', options: libraries.filter((l) => l.kind === 'shared').map(option) },
			{ title: 'Other people', options: libraries.filter((l) => l.kind === 'person').map(option) }
		].filter((g) => g.options.length)
	);

	async function pick(id: number | null) {
		if (busy) return;
		open = false;
		root?.querySelector<HTMLButtonElement>('button')?.focus();
		if (id === (current?.id ?? null)) return;
		busy = true;
		try {
			await switchLibrary(id === home ? null : (id ?? 'all'));
		} finally {
			busy = false;
		}
	}

	function onpointerdown(e: PointerEvent) {
		if (open && root && !root.contains(e.target as Node)) open = false;
	}
	function onkeydown(e: KeyboardEvent) {
		if (open && e.key === 'Escape') {
			open = false;
			root?.querySelector<HTMLButtonElement>('button')?.focus();
		}
	}
</script>

<svelte:window {onpointerdown} {onkeydown} />

{#snippet books()}
	<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
		<path d="M4 4h4v16H4zM8 4h4v16H8zM13.5 5.2l3.8-1 4 15.4-3.8 1z" />
	</svg>
{/snippet}

{#if libraries.length}
	<div class="relative" bind:this={root}>
		<button
			class="btn-ghost gap-2 px-2.5 {(current?.id ?? null) !== home ? 'text-accent' : ''}"
			title="Library: {label}"
			aria-haspopup="true"
			aria-expanded={open}
			aria-busy={busy}
			onclick={() => (open = !open)}
		>
			{@render books()}
			<span class="sr-only">Library:</span>
			<span class="max-w-40 truncate max-lg:sr-only">{label}</span>
		</button>

		{#if open}
			<!-- Phones: the button is mid-bar, so the menu hangs from the screen's edge. -->
			<div class="absolute right-0 z-40 mt-2 max-h-[70dvh] w-72 overflow-y-auto rounded-card border border-line bg-surface p-2 shadow-card max-sm:fixed max-sm:inset-x-4 max-sm:top-14 max-sm:w-auto" role="radiogroup" aria-label="Library">
				{#each groups as group (group.title)}
					{#if group.title}<p class="eyebrow px-2 pt-3 pb-1" aria-hidden="true">{group.title}</p>{/if}
					{#each group.options as o (o.id)}
						{@const on = o.id === (current?.id ?? null)}
						<button
							type="button"
							role="radio"
							aria-checked={on}
							class="flex w-full items-center gap-3 rounded-[calc(var(--radius-card)-2px)] px-2 py-2 text-left text-sm hover:bg-surface-2 {on ? 'bg-surface-2' : ''}"
							onclick={() => pick(o.id)}
						>
							<span class="grid h-6 w-6 shrink-0 place-items-center" aria-hidden="true">
								{#if o.icon}<MagicShelfIcon icon={o.icon} size={18} />
								{:else if group.title === 'Other people'}<Icon name="user" size={18} />
								{:else}{@render books()}{/if}
							</span>
							<span class="min-w-0 flex-1 truncate">{o.label}</span>
							{#if o.locked}<span class="shrink-0 text-subtle" title="Private"><Icon name="lock" size={14} /><span class="sr-only">Private</span></span>{/if}
							{#if on}<span class="h-2 w-2 shrink-0 rounded-full bg-accent" aria-hidden="true"></span>{/if}
						</button>
					{/each}
				{/each}
			</div>
		{/if}
	</div>
{/if}
