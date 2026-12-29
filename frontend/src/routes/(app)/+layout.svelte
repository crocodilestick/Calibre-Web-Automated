<script lang="ts">
	import { untrack } from 'svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import { afterNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import Brand from '$lib/components/Brand.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import LibraryNote from '$lib/components/LibraryNote.svelte';
	import NavProgress from '$lib/components/NavProgress.svelte';
	import SelectionBar from '$lib/components/selection/SelectionBar.svelte';
	import EditQueueDone from '$lib/components/queue/EditQueueDone.svelte';
	import Sidebar from '$lib/components/Sidebar.svelte';
	import WikiPanel from '$lib/components/wiki/WikiPanel.svelte';
	import TopBar from '$lib/components/TopBar.svelte';
	import { session } from '$lib/state/session.svelte';
	import { rememberPlace } from '$lib/last-place';
	import { theme } from '$lib/state/theme.svelte';
	import { findTarget, reveal } from '$lib/search/reveal';

	let { data, children } = $props();

	$effect.pre(() => {
		session.user = data.user;
		session.shelves = data.shelves;
		session.magicShelves = data.magicShelves;
		session.libraryChoice = data.libraryChoice;
	});
	// The night palette follows the signed-in user to every device; guests keep this device's.
	$effect(() => {
		const palette = data.user?.anonymous ? null : data.user?.theme_palette;
		// untrack: only a new session value should apply, not this device's own later picks.
		if (palette) untrack(() => theme.setPalette(palette));
	});

	let drawer = $state(false);
	let menu = $state<HTMLDialogElement>();
	const desktop = new MediaQuery('(min-width: 64rem)');
	function closeMenu() {
		menu?.close();
		drawer = false;
	}
	$effect(() => {
		if (desktop.current) closeMenu();
		else if (menu && !menu.open) menu.showModal();
	});
	afterNavigate((nav) => {
		closeMenu();
		if (nav.to && !page.error) rememberPlace(nav.to.url);
		// A link to a setting (#find=Label) opened fresh, from history or another page;
		// the search bar reveals the ones it opens itself.
		if (nav.type === 'goto') return;
		const label = findTarget(location.hash);
		if (label) reveal(label);
	});
</script>

<NavProgress />

<!-- isolate: pages can paint a backdrop (z-index -1) above the body background, below content. -->
<div class="isolate flex min-h-dvh">
	<aside class="thin-scroll sticky top-0 hidden h-dvh w-64 shrink-0 overflow-y-auto border-r border-line bg-sidebar lg:block">
		<div class="px-8 pt-8 pb-8"><Brand /></div>
		<Sidebar />
	</aside>

	{#if drawer}
		<!-- A click on the backdrop lands on the dialog itself. -->
		<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
		<dialog bind:this={menu} aria-label="Menu"
			oncancel={(e) => { e.preventDefault(); closeMenu(); }}
			onclick={(e) => e.target === menu && closeMenu()}
			class="fixed inset-y-0 left-0 m-0 h-dvh max-h-none w-72 max-w-[85vw] overflow-hidden border-r border-line bg-sidebar p-0 text-fg shadow-card backdrop:bg-black/60 lg:hidden">
			<aside class="thin-scroll h-full overflow-y-auto">
				<div class="flex items-start justify-between px-8 pt-6 pb-6">
					<Brand />
					<!-- svelte-ignore a11y_autofocus -->
					<button class="btn-ghost -mr-4 px-2" onclick={closeMenu} aria-label="Close menu" autofocus>
						<Icon name="x" />
					</button>
				</div>
				<Sidebar onnavigate={closeMenu} />
			</aside>
		</dialog>
	{/if}

	<div class="flex min-w-0 flex-1 flex-col">
		<TopBar onmenu={() => (drawer = true)} />
		<LibraryNote />
		<main class="mx-auto w-full max-w-[112rem] flex-1 px-4 pt-4 pb-16 sm:px-6 lg:px-12">
			{@render children()}
		</main>
		<SelectionBar />
		<EditQueueDone />
	</div>
	<WikiPanel />
</div>
