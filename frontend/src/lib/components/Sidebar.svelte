<script lang="ts">
	import { translateServer } from '$lib/i18n';
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import { AVATAR_EVENT, auth, avatars, type SidebarSection } from '$api';
	import RankList from '$lib/components/admin/RankList.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { BROWSE, LISTS } from '$lib/nav';
	import SidebarNotice from '$lib/components/SidebarNotice.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import { colorsFor } from '$lib/spines';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { session } from '$lib/state/session.svelte';

	let { onnavigate }: { onnavigate?: () => void } = $props();

	const browse = $derived(BROWSE.filter((b) => session.user?.sidebar[b.key] ?? true));
	const reading = $derived(
		LISTS.filter((l) => (session.user?.sidebar[l.key] ?? true) && (session.loggedIn || !l.personal))
	);
	const path = $derived(page.url.pathname);

	// Section order is per user (view_settings.sidebar_order); Reorder mode edits it in place.
	const DEFAULT_ORDER: SidebarSection[] = ['browse', 'reading', 'shelves', 'magic_shelves', 'account'];
	const SECTION_LABELS: Record<SidebarSection, string> = {
		browse: 'Library',
		reading: 'Reading',
		shelves: 'Shelves',
		magic_shelves: 'Magic shelves',
		account: 'Account'
	};
	const order = $derived<SidebarSection[]>(session.user?.sidebar_order ?? DEFAULT_ORDER);
	const isDefault = $derived(order.join() === DEFAULT_ORDER.join());
	let reordering = $state(false);
	let orderError = $state('');

	async function saveOrder(picked: string[]) {
		const next = picked as SidebarSection[];
		if (!session.user) return;
		const before = session.user.sidebar_order;
		session.user.sidebar_order = next.length ? next : DEFAULT_ORDER;
		orderError = '';
		try {
			await auth.updateProfile({ sidebar_order: next });
		} catch {
			session.user.sidebar_order = before;
			orderError = 'The order could not be saved.';
		}
	}
	// Long shelf lists (#1009): each list can fold away, and shows the first SHORT_LIST
	// until "Show all". Both choices are remembered in this browser.
	const SHORT_LIST = 8;
	const FOLD_KEY = 'cwa.sidebar.folded';
	type Foldable = 'shelves' | 'magic_shelves';
	let folded = $state<Record<Foldable, boolean>>({ shelves: false, magic_shelves: false });
	let showAll = $state<Record<Foldable, boolean>>({ shelves: false, magic_shelves: false });
	try {
		const saved = JSON.parse(localStorage.getItem(FOLD_KEY) ?? '{}');
		folded = { shelves: !!saved.shelves, magic_shelves: !!saved.magic_shelves };
		showAll = { shelves: !!saved.all_shelves, magic_shelves: !!saved.all_magic_shelves };
	} catch {
		// No storage (private mode) or bad JSON: start unfolded.
	}
	function remember() {
		try {
			localStorage.setItem(FOLD_KEY, JSON.stringify({ ...folded, all_shelves: showAll.shelves, all_magic_shelves: showAll.magic_shelves }));
		} catch {
			// Not saved; the choice still holds for this page.
		}
	}
	function toggleFold(key: Foldable) {
		folded[key] = !folded[key];
		remember();
	}
	function toggleAll(key: Foldable) {
		showAll[key] = !showAll[key];
		remember();
	}
	/** The rows to show: all, the first SHORT_LIST, or none, but always the open one. */
	function visibleRows<T extends { id: number }>(key: Foldable, rows: T[], href: (row: T) => string): T[] {
		if (!folded[key] && (showAll[key] || rows.length <= SHORT_LIST + 1)) return rows;
		const head = folded[key] ? [] : rows.slice(0, SHORT_LIST);
		const current = rows.find((r) => active(href(r)));
		return current && !head.includes(current) ? [...head, current] : head;
	}

	const admin = $derived(session.can('admin'));
	// New books come in while the app is open, so look again on every page.
	$effect(() => {
		path;
		if (admin) reviewQueue.refresh();
	});
	// Stats, Review and Duplicates have their own links, so Settings stays unlit there.
	// KOReader lives at /settings/koreader but is a Settings tab for admins.
	const adminSettingsActive = $derived(
		(active(`${base}/admin`) && !active(`${base}/admin/stats`) && !active(`${base}/admin/review`) && !active(`${base}/admin/duplicates`)) ||
			(admin && active(`${base}/settings/koreader`))
	);

	// Profile picture (classic user_profiles.json); refreshed when settings changes it.
	let avatar = $state<string | null>(null);
	$effect(() => {
		if (!session.loggedIn) {
			avatar = null;
			return;
		}
		const load = () =>
			avatars.me().then((r) => (avatar = r.image)).catch(() => (avatar = null));
		load();
		window.addEventListener(AVATAR_EVENT, load);
		return () => window.removeEventListener(AVATAR_EVENT, load);
	});

	function active(href: string, exact = false) {
		return exact ? path === href || path === `${href}/` : path === href || path.startsWith(`${href}/`);
	}

	const linkClass =
		'group flex min-h-10 items-center gap-3 rounded-lg px-3 text-[0.95rem] transition-colors hover:bg-surface-2 hover:text-accent aria-[current=page]:bg-surface-2 aria-[current=page]:text-accent';
	const ADD = { shelves: 'New shelf', magic_shelves: 'New magic shelf' };
	const FOLD = { shelves: 'Shelves', magic_shelves: 'Magic shelves' };
	// Small, quiet line icons that pick up the accent with their link.
	const iconClass = 'shrink-0 text-subtle transition-colors group-hover:text-accent group-aria-[current=page]:text-accent';
</script>

{#snippet add(href: string, label: string)}
	<!-- Sits on the eyebrow's baseline; 28px target, larger than the glyph. -->
	<a
		{href}
		onclick={onnavigate}
		title={label}
		aria-label={label}
		class="-mt-2 ml-auto grid size-7 place-items-center rounded-md text-subtle transition-colors hover:bg-surface-2 hover:text-accent"
	>
		<Icon name="plus" size={15} />
	</a>
{/snippet}

{#snippet fold(key: Foldable, label: string, count: number)}
	<button
		type="button"
		class="-mt-2 grid size-7 place-items-center rounded-md text-subtle transition-colors hover:bg-surface-2 hover:text-accent"
		class:ml-auto={!session.loggedIn}
		aria-expanded={!folded[key]}
		aria-label="{folded[key] ? 'Show' : 'Hide'} {label} ({count})"
		title="{folded[key] ? 'Show' : 'Hide'} {label}"
		onclick={() => toggleFold(key)}
	>
		<span class="transition-transform" class:-rotate-90={folded[key]}><Icon name="chevron_down" size={14} /></span>
	</button>
{/snippet}

{#snippet more(key: Foldable, total: number)}
	{#if !folded[key] && total > SHORT_LIST + 1}
		<button type="button" class="px-3 py-1 text-left text-xs text-subtle hover:text-accent" onclick={() => toggleAll(key)}>
			{showAll[key] ? 'Show fewer' : `Show all ${total}`}
		</button>
	{/if}
{/snippet}

{#snippet browseSection()}
	<div class="flex flex-col gap-0.5">
		<a href="{base}/" onclick={onnavigate} aria-current={active(base, true) ? 'page' : undefined} class={linkClass}>
			<Icon name="library" size={17} class={iconClass} />The stacks
		</a>
		<a href="{base}/search" onclick={onnavigate} aria-current={active(`${base}/search`) && !(session.user?.request_link?.internal && active(`${base}${session.user.request_link.url}`)) ? 'page' : undefined} class={linkClass}>
			<Icon name="search" size={17} class={iconClass} />Search
		</a>
		{#if session.can('upload')}
			<a href="{base}/upload" onclick={onnavigate} aria-current={active(`${base}/upload`) ? 'page' : undefined} class={linkClass}>
				<Icon name="upload" size={17} class={iconClass} />Upload books
			</a>
		{/if}
		{#if session.user?.features?.web_stories}
			<a href="{base}/stories" onclick={onnavigate} aria-current={active(`${base}/stories`) ? 'page' : undefined} class={linkClass}>
				<Icon name="feather" size={17} class={iconClass} />Web stories
			</a>
		{/if}
		{#if session.user?.request_link?.internal}
			{@const to = `${base}${session.user.request_link.url}`}
			<!-- For people who may only wait for books, the request page is Upcoming, linked below. -->
			{#if session.user.request_link.url !== '/upcoming'}
				<a href={to} onclick={onnavigate} aria-current={active(to) ? 'page' : undefined} class={linkClass}>
					<Icon name="download" size={17} class={iconClass} />{translateServer(session.user.request_link.label)}
				</a>
			{/if}
		{:else if session.user?.request_link}
			<!-- #1297: the admin's own request form or app, in a new tab. -->
			<a href={session.user.request_link.url} target="_blank" rel="noopener noreferrer" onclick={onnavigate} class={linkClass}>
				<Icon name="external" size={17} class={iconClass} />{translateServer(session.user.request_link.label)}
			</a>
		{/if}
		{#if session.user?.features?.upcoming}
			<a href="{base}/upcoming" onclick={onnavigate} aria-current={active(`${base}/upcoming`) ? 'page' : undefined} class={linkClass}>
				<Icon name="calendar" size={17} class={iconClass} />Upcoming
				<SidebarNotice count={session.user.series_news ?? 0} label={`${session.user.series_news ?? 0} new in your series`} title="New in your series" />
			</a>
		{/if}
		{#if session.can('edit') || session.can('admin')}
			<a href="{base}/table" onclick={onnavigate} aria-current={active(`${base}/table`) ? 'page' : undefined} class={linkClass}>
				<Icon name="table" size={17} class={iconClass} />Book table
			</a>
			{#if session.user?.features?.whole_library !== false}
				<a href="{base}/metadata" onclick={onnavigate} aria-current={active(`${base}/metadata`) ? 'page' : undefined} class={linkClass}>
					<Icon name="merge" size={17} class={iconClass} />Metadata manager
				</a>
			{/if}
		{/if}
		{#each browse as item (item.kind)}
			<a
				href="{base}/browse/{item.kind}"
				onclick={onnavigate}
				aria-current={active(`${base}/browse/${item.kind}`) ? 'page' : undefined}
				class={linkClass}><Icon name={item.icon} size={17} class={iconClass} />{item.label}</a
			>
		{/each}
	</div>
{/snippet}

{#snippet readingSection()}
	{#if reading.length}
		<div class="flex flex-col gap-0.5">
			<span class="eyebrow px-3 pb-2">Reading</span>
			{#each reading as item (item.kind)}
				<a
					href="{base}/lists/{item.kind}"
					onclick={onnavigate}
					aria-current={active(`${base}/lists/${item.kind}`) ? 'page' : undefined}
					class={linkClass}><Icon name={item.icon} size={17} class={iconClass} />{item.label}</a
				>
			{/each}
			{#if session.loggedIn}
				<a
					href="{base}/reading"
					onclick={onnavigate}
					aria-current={active(`${base}/reading`) ? 'page' : undefined}
					class={linkClass}><Icon name="chart" size={17} class={iconClass} />My reading</a
				>
				<a
					href="{base}/recap"
					onclick={onnavigate}
					aria-current={active(`${base}/recap`) ? 'page' : undefined}
					class={linkClass}><Icon name="sparkles" size={17} class={iconClass} />Your year in books</a
				>
			{/if}
		</div>
	{/if}
{/snippet}

{#snippet shelvesSection()}
	{#if session.shelves.length || session.loggedIn}
		<div class="flex flex-col gap-0.5">
			<div class="flex items-center pr-1">
				<a href="{base}/shelves" onclick={onnavigate} class="eyebrow px-3 pb-2 hover:text-accent">Shelves</a>
				{#if session.loggedIn}{@render add(`${base}/shelves?new`, ADD.shelves)}{/if}
				{#if session.shelves.length}{@render fold('shelves', FOLD.shelves, session.shelves.length)}{/if}
			</div>
			{#each visibleRows('shelves', session.shelves, (s) => `${base}/shelves/${s.id}`) as shelf (shelf.id)}
				{@const [color] = colorsFor(shelf.id, shelf.name)}
				<a
					href="{base}/shelves/{shelf.id}"
					onclick={onnavigate}
					aria-current={active(`${base}/shelves/${shelf.id}`) ? 'page' : undefined}
					class={linkClass}
				>
					<span class="grid w-[17px] shrink-0 place-items-center" aria-hidden="true"><span class="h-[18px] w-2 rounded-[2px]" style="background:{color}"></span></span>
					<span class="truncate">{shelf.name}</span>
					<span class="ml-auto text-xs text-subtle tabular-nums">{shelf.count}</span>
				</a>
			{/each}
			{@render more('shelves', session.shelves.length)}
		</div>
	{/if}
{/snippet}

{#snippet magicSection()}
	{#if session.magicShelves.length || session.loggedIn}
		<div class="flex flex-col gap-0.5">
			<div class="flex items-center pr-1">
				<span class="eyebrow px-3 pb-2">Magic shelves</span>
				{#if session.loggedIn}{@render add(`${base}/magic-shelves/new`, ADD.magic_shelves)}{/if}
				{#if session.magicShelves.length}{@render fold('magic_shelves', FOLD.magic_shelves, session.magicShelves.length)}{/if}
			</div>
			{#each visibleRows('magic_shelves', session.magicShelves, (s) => `${base}/magic-shelves/${s.id}`) as shelf (shelf.id)}
				<a
					href="{base}/magic-shelves/{shelf.id}"
					onclick={onnavigate}
					aria-current={active(`${base}/magic-shelves/${shelf.id}`) ? 'page' : undefined}
					class={linkClass}
				>
					<span class="grid w-[17px] shrink-0 place-items-center text-accent"><MagicShelfIcon icon={shelf.icon} size={15} /></span>
					<span class="truncate">{shelf.name}</span>
					{#if shelf.count !== null}<span class="ml-auto text-xs text-subtle tabular-nums">{shelf.count}</span>{/if}
				</a>
			{/each}
			{@render more('magic_shelves', session.magicShelves.length)}
		</div>
	{/if}
{/snippet}

{#snippet accountSection()}
	{#if session.loggedIn}
		<div class={["flex flex-col gap-0.5", order.at(-1) === 'account' && "border-t border-line pt-4"]}>
			<a href="{base}/tasks" onclick={onnavigate} aria-current={active(`${base}/tasks`) ? 'page' : undefined} class={linkClass}>
				<Icon name="list_checks" size={17} class={iconClass} /><span class="truncate">Tasks</span>
			</a>
			<a href="{base}/wiki" onclick={onnavigate} aria-current={active(`${base}/wiki`) ? 'page' : undefined} class={linkClass}>
				<Icon name="help" size={17} class={iconClass} /><span class="truncate">Wiki</span>
			</a>
			{#if admin}
				<a href="{base}/admin/stats" onclick={onnavigate} aria-current={active(`${base}/admin/stats`) ? 'page' : undefined} class={linkClass}>
					<Icon name="chart" size={17} class={iconClass} /><span class="truncate">Stats</span>
				</a>
				<a href="{base}/admin/review" onclick={onnavigate} aria-current={active(`${base}/admin/review`) ? 'page' : undefined} class={linkClass}>
					<Icon name="circle_check" size={17} class={iconClass} /><span class="truncate">Review</span>
					<SidebarNotice count={reviewQueue.waiting} label={`${reviewQueue.waiting} waiting for you`} title={[reviewQueue.kids && `Kids: ${reviewQueue.kids}`, reviewQueue.requests && `Requests: ${reviewQueue.requests}`, reviewQueue.held && `Hidden books: ${reviewQueue.held}`, reviewQueue.hardcover && `Hardcover matches: ${reviewQueue.hardcover}`].filter(Boolean).join(', ')} />
				</a>
				{#if session.user?.sidebar.duplicates ?? true}
					<a href="{base}/admin/duplicates" onclick={onnavigate} aria-current={active(`${base}/admin/duplicates`) ? 'page' : undefined} class={linkClass}>
						<Icon name="copy" size={17} class={iconClass} /><span class="truncate">Duplicates</span>
						<SidebarNotice count={reviewQueue.duplicates} label={`${reviewQueue.duplicates} to look at`} />
					</a>
				{/if}
				<!-- Admins: server-wide admin is "Settings", their own account is "Profile" (classic's naming confused users). -->
				<a href="{base}/admin" onclick={onnavigate} aria-current={adminSettingsActive ? 'page' : undefined} class={linkClass}>
					<Icon name="sliders" size={17} class={iconClass} /><span class="truncate">Settings</span>
				</a>
			{/if}
			<!-- One identity entry: picture (or initial), name and role; opens your own settings. -->
			<a
				href="{base}/settings"
				onclick={onnavigate}
				aria-current={active(`${base}/settings`) && !adminSettingsActive ? 'page' : undefined}
				title={admin ? 'Profile' : 'Your settings'}
				class="{linkClass} mt-3 min-h-14 py-2"
			>
				{#if avatar}
					<img src={avatar} alt="" class="-ml-1 size-9 shrink-0 rounded-full object-cover ring-1 ring-accent/60" />
				{:else}
					<span class="-ml-1 grid size-9 shrink-0 place-items-center rounded-full bg-surface-3 font-bold text-accent" aria-hidden="true">
						{session.user?.name.slice(0, 1).toUpperCase()}
					</span>
				{/if}
				<span class="flex min-w-0 flex-col leading-tight">
					<span class="truncate">{session.user?.name}</span>
					<span class="truncate text-xs text-subtle">{admin ? 'Admin · Profile' : 'Your settings'}</span>
				</span>
			</a>
		</div>
	{/if}
{/snippet}

<nav class="flex flex-col gap-9 px-5 pt-2 pb-8" aria-label="Library">
	{#if reordering}
		<div class="flex flex-col gap-3">
			<p class="eyebrow px-3">Sidebar order</p>
			<p class="px-3 text-sm text-muted">Drag the sections, or use the arrows. Only you see this order.</p>
			<div class="-mx-2"><RankList {order} labels={SECTION_LABELS} name="section" numbered={false} top="Top of the sidebar" bottom="Bottom" onchange={saveOrder} /></div>
			{#if orderError}<p class="px-3 text-sm text-danger" role="alert">{orderError}</p>{/if}
			<div class="flex items-center gap-2 px-1">
				<button type="button" class="btn-primary" onclick={() => (reordering = false)}>Done</button>
				<button type="button" class="btn-ghost" onclick={() => saveOrder([])} disabled={isDefault}>Reset</button>
			</div>
		</div>
	{:else}
		{#each order as key (key)}
			{#if key === 'browse'}{@render browseSection()}
			{:else if key === 'reading'}{@render readingSection()}
			{:else if key === 'shelves'}{@render shelvesSection()}
			{:else if key === 'magic_shelves'}{@render magicSection()}
			{:else if key === 'account'}{@render accountSection()}{/if}
		{/each}
		{#if session.loggedIn}
			<button
				type="button"
				class="-mt-5 flex items-center gap-2 self-start rounded-md px-3 py-1 text-xs text-subtle transition-colors hover:text-accent"
				onclick={() => (reordering = true)}
			>
				<Icon name="grip" size={14} />Reorder sections
			</button>
		{/if}
	{/if}
</nav>
