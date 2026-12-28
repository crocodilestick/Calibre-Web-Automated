<script lang="ts">
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import { session } from '$lib/state/session.svelte';

	// Each section is a book spine on the admin shelf; the open one stands taller.
	// Grouped by what people come to change: who gets in, how books come in and are kept,
	// the services and devices they go to, then the running server.
	const TABS: { href: string; label: string; hue: string; path?: string; opens?: string }[] = [
		{ href: 'users', label: 'Users', hue: '#7a2e2a' },
		{ href: 'sign-in', label: 'Sign-in', hue: '#2f4f6b' },
		{ href: 'libraries', label: 'Libraries', hue: '#2f5a4f' },
		{ href: 'import', label: 'Import', hue: '#5b4a1f' },
		{ href: 'metadata', label: 'Metadata', hue: '#3f5a6b' },
		{ href: 'review', label: 'Review', hue: '#5a3b2a' },
		{ href: 'duplicates', label: 'Duplicates', hue: '#2a5a5a', opens: '/admin/duplicates/settings' },
		{ href: 'integrations', label: 'Integrations', hue: '#5a3a5c' },
		{ href: 'hardcover', label: 'Hardcover', hue: '#3a5a4a' },
		{ href: 'koreader', label: 'KOReader', hue: '#6b4a2a', path: '/settings/koreader' },
		{ href: 'kobo', label: 'Kobo', hue: '#2f5a6b' },
		{ href: 'mail', label: 'Email server', hue: '#5c2f45' },
		{ href: 'view', label: 'View defaults', hue: '#3a4a6b' },
		{ href: 'tasks', label: 'Tasks', hue: '#3d5a3a' },
		{ href: 'updates', label: 'Updates', hue: '#6b3b1f' },
		{ href: 'maintenance', label: 'Maintenance', hue: '#4a4f2a' },
		{ href: 'logs', label: 'Logs', hue: '#4a3a2a' },
		{ href: 'server', label: 'Server', hue: '#6b2a3a' },
		{ href: 'stats', label: 'CWA stats', hue: '#4f5a24' },
		{ href: 'support', label: 'Support', hue: '#6b4a1f' }
	];

	const path = $derived(page.url.pathname);
	// KOReader is everyone's own page too (setup steps), so it keeps its /settings address.
	const url = (tab: { href: string; path?: string }) => `${base}${tab.path ?? `/admin/${tab.href}`}`;
	// `opens`: the first view of a tab whose own address is another of its views.
	let shelf = $state<HTMLUListElement>();
	const active = (tab: { href: string; path?: string }) => path.startsWith(url(tab));

	// The shelf is wider than the page: bring the open tab into view.
	function showOpen() {
		const tab = shelf?.querySelector<HTMLElement>('[aria-current]');
		if (!shelf || !tab) return;
		const [box, spine] = [shelf.getBoundingClientRect(), tab.getBoundingClientRect()];
		const arrow = 40;
		if (spine.left < box.left + arrow || spine.right > box.right - arrow) shelf.scrollLeft += spine.left - box.left - (box.width - spine.width) / 2;
	}
	$effect(() => {
		void path;
		showOpen();
	});
	// Until the font arrives the labels are wider or narrower, and the tab lands somewhere else.
	onMount(() => void document.fonts.ready.then(showOpen));

	/** Whether tabs are hidden to the left and to the right. */
	let more = $state({ left: false, right: false });
	function measure() {
		if (!shelf) return;
		const { scrollLeft, clientWidth, scrollWidth } = shelf;
		more = { left: scrollLeft > 1, right: scrollLeft + clientWidth < scrollWidth - 1 };
	}
	$effect(() => {
		if (!shelf) return;
		const sizes = new ResizeObserver(measure);
		sizes.observe(shelf);
		return () => sizes.disconnect();
	});
	function turn(by: 1 | -1) {
		const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
		shelf?.scrollBy({ left: by * shelf.clientWidth * 0.7, behavior: calm ? 'auto' : 'smooth' });
	}
</script>

<nav aria-label="Settings" class="admin-shelf mb-8 w-full max-w-full min-w-0 [contain:inline-size]">
	<!-- No scrollbar: with a mouse, faded edges and arrows; on a touch screen, a swipe. The arrows stay
	     out of the tab order: the keyboard reaches every tab, which scrolls into view by itself. -->
	<div class="relative">
		<ul bind:this={shelf} onscroll={measure} class="shelf flex items-end gap-1.5 overflow-x-auto px-2 pt-3" class:more-left={more.left} class:more-right={more.right}>
			{#each TABS as tab (tab.href)}
				<li>
					<a
						href={tab.opens ? base + tab.opens : url(tab)}
						aria-current={active(tab) ? 'page' : undefined}
						class="spine-tab"
						style="--spine: {tab.hue}"
					>
						<span>{tab.label}</span>
					</a>
				</li>
			{/each}
		</ul>
		{#if more.left}
			<button type="button" class="turn left-0" tabindex="-1" aria-label="Earlier tabs" onclick={() => turn(-1)}><Icon name="chevron_left" size={18} /></button>
		{/if}
		{#if more.right}
			<button type="button" class="turn right-0" tabindex="-1" aria-label="More tabs" onclick={() => turn(1)}><Icon name="chevron_right" size={18} /></button>
		{/if}
	</div>
	<div class="plank" aria-hidden="true"></div>
</nav>

<style>
	.shelf {
		--left: 0px;
		--right: 0px;
		scrollbar-width: none;
		mask-image: linear-gradient(90deg, transparent, #000 var(--left), #000 calc(100% - var(--right)), transparent);
	}
	.shelf::-webkit-scrollbar {
		display: none;
	}
	.turn {
		display: none;
		position: absolute;
		bottom: 0.5rem;
		width: 2rem;
		height: 2rem;
		place-items: center;
		border: 1px solid var(--color-line);
		border-radius: 9999px;
		background: var(--color-surface-2);
		color: var(--color-fg);
	}
	.turn:hover {
		border-color: var(--color-accent);
		color: var(--color-accent);
	}
	@media (hover: hover) and (pointer: fine) {
		.more-left {
			--left: 3.5rem;
		}
		.more-right {
			--right: 3.5rem;
		}
		.turn {
			display: grid;
		}
	}
	.spine-tab {
		display: flex;
		align-items: flex-end;
		height: 3rem;
		padding: 0 0.9rem 0.55rem;
		border-radius: 3px 3px 0 0;
		background:
			linear-gradient(90deg, rgb(0 0 0 / 0.25), transparent 18%, transparent 82%, rgb(0 0 0 / 0.3)),
			var(--spine);
		color: #ede4cf;
		font-family: var(--font-serif);
		font-size: 1.05rem;
		white-space: nowrap;
		box-shadow: inset 0 3px 0 rgb(255 255 255 / 0.06);
		transition: height 150ms ease;
	}
	.spine-tab:hover {
		height: 3.4rem;
	}
	.spine-tab[aria-current='page'] {
		height: 3.9rem;
		box-shadow:
			inset 0 3px 0 var(--color-accent),
			inset 0 -2px 0 rgb(0 0 0 / 0.2);
	}
	.plank {
		height: 0.7rem;
		border-radius: 2px;
		background: linear-gradient(#6b4a2b, #4a321d);
		box-shadow: 0 6px 12px rgb(0 0 0 / 0.35);
	}
</style>
