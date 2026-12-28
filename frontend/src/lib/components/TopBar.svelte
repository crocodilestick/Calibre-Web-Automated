<script lang="ts">
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { auth } from '$api';
	import { session } from '$lib/state/session.svelte';
	import { ASK_EVENT } from '$lib/search/ask';
	import { theme } from '$lib/state/theme.svelte';
	import Icon from './Icon.svelte';
	import QuickSearch from './QuickSearch.svelte';
	import Inbox from './Inbox.svelte';
	import LibrarySwitcher from './LibrarySwitcher.svelte';
	import PalettePicker from './PalettePicker.svelte';

	let { onmenu }: { onmenu: () => void } = $props();

	const waiting = $derived(!!(session.user?.library_offers || session.user?.child_requests || session.user?.child_uploads));
	let signingOut = $state(false);
	let bar: HTMLElement | undefined = $state();
	let phoneSearch = $state(false);
	/** Text another part of the app wants searched ("/wiki "); `n` makes the same text count twice. */
	let asked = $state({ text: '', n: 0 });
	$effect(() => {
		const ask = (event: Event) => {
			const desktop = bar?.querySelector('input');
			if (!desktop || desktop.offsetParent === null) phoneSearch = true;
			asked = { text: (event as CustomEvent<string>).detail, n: asked.n + 1 };
		};
		window.addEventListener(ASK_EVENT, ask);
		return () => window.removeEventListener(ASK_EVENT, ask);
	});

	// "/" jumps to search, like most library and code tools. Typing "/" in the bar
	// itself starts a filter (see QuickSearch).
	function onkeydown(event: KeyboardEvent) {
		const target = event.target as HTMLElement;
		if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return;
		if (target.closest('input, textarea, select, [contenteditable="true"]')) return;
		event.preventDefault();
		const desktop = bar?.querySelector('input');
		if (desktop && desktop.offsetParent !== null) desktop.focus();
		else phoneSearch = true;
	}

	async function logout() {
		signingOut = true;
		try {
			await auth.logout();
		} finally {
			session.clear();
			await goto(`${base}/login`, { invalidateAll: true });
			signingOut = false;
		}
	}
</script>

<svelte:window {onkeydown} />

<header class="sticky top-0 z-30 flex h-16 items-center gap-3 max-[24rem]:gap-1.5 bg-bg/90 px-4 backdrop-blur sm:px-6 lg:px-12">
	<button class="btn-ghost -ml-2 px-2 lg:hidden" onclick={onmenu} aria-label="Open menu">
		<Icon name="menu" />
	</button>
	<a href="{base}/" class="font-serif text-2xl leading-none max-[24rem]:text-xl lg:hidden">
		The <span class="text-accent italic">stacks</span>
	</a>

	<button class="btn-ghost ml-auto px-2.5 sm:hidden" aria-label="Search" onclick={() => (phoneSearch = true)}><Icon name="search" /></button>
	<!-- Phones with the library menu have no room for this one; the side menu has it too. -->
	{#if session.can('upload')}
		<a href="{base}/upload" class="btn-ghost -ml-2 px-2.5 lg:hidden {session.menuLibraries.length ? 'max-sm:hidden' : ''}" aria-label="Upload books" title="Upload books">
			<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
				<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12" />
			</svg>
		</a>
	{/if}
	<div class="relative ml-auto hidden max-w-xl flex-1 sm:block lg:ml-0" bind:this={bar}>
		<QuickSearch {asked} />
	</div>

	<div class="flex items-center gap-1 max-[24rem]:gap-0 sm:ml-auto">
		<Inbox />
		<LibrarySwitcher />
		<!-- Phones have no room for this one beside the inbox; Settings has the palettes too. -->
		<div class={waiting ? 'max-sm:hidden' : ''}><PalettePicker /></div>
		<button
			class="btn-ghost px-2.5"
			onclick={() => theme.toggle()}
			title={theme.choice === 'dark' ? 'Switch to daylight' : 'Switch to night'}
		>
			<Icon name={theme.choice === 'dark' ? 'moon' : 'sun'} />
			<span class="sr-only">{theme.choice === 'dark' ? 'Switch to daylight' : 'Switch to night'}</span>
		</button>
		{#if session.loggedIn}
			<button class="btn-ghost px-2.5" onclick={logout} disabled={signingOut} title="Log out">
				<Icon name="logout" />
				<span class="sr-only">Log out</span>
			</button>
		{:else}
			<a class="btn-outline" href="{base}/login">Log in</a>
		{/if}
	</div>

	{#if phoneSearch}
		<!-- Phones: the bar opens over the header, results fill the screen below it. -->
		<div class="absolute inset-x-0 top-0 z-50 flex h-16 items-center gap-2 bg-bg px-3 sm:hidden">
			<div class="phone-search min-w-0 flex-1"><QuickSearch autofocus {asked} onclose={() => ((phoneSearch = false), (asked = { text: '', n: 0 }))} /></div>
			<button class="btn-ghost shrink-0 px-2.5" onclick={() => (phoneSearch = false)} aria-label="Close search"><Icon name="x" /></button>
		</div>
	{/if}
</header>

<style>
	.phone-search :global(.search-panel) {
		position: fixed;
		inset-inline: 0.5rem;
		top: 4.25rem;
		max-height: calc(100dvh - 5rem);
	}
</style>
