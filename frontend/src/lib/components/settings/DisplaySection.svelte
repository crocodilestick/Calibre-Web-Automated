<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	// Display preferences from the classic /me page: magic shelf order and visibility, and the
	// OPDS root catalog's order and hidden entries. Saved through PATCH /auth/me.
	import { auth, shelves, type DisplayPreferences, type ProfileChanges, type UserProfile } from '$api';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import { HOME_PAGES } from '$lib/home';
	import { translateServer } from '$lib/i18n';

	let { profile, onupdated }: { profile: UserProfile; onupdated: (p: UserProfile) => void } = $props();

	const MODE_LABELS: Record<string, string> = {
		manual: 'My own order',
		name_asc: 'Name A–Z',
		name_desc: 'Name Z–A',
		book_count_desc: 'Most books first',
		book_count_asc: 'Fewest books first',
		created_desc: 'Newest first',
		created_asc: 'Oldest first',
		modified_desc: 'Recently changed first',
		modified_asc: 'Least recently changed first'
	};

	const display = $derived(profile.profile.display);
	const fromDisplay = (d: DisplayPreferences) => ({
		mode: d.magic_shelf_order_mode,
		order: [...d.magic_shelf_order],
		hidden: Object.fromEntries(d.magic_shelves.map((s) => [s.id, s.hidden])) as Record<number, boolean>,
		opdsOrder: [...d.opds_root_order],
		opdsHidden: Object.fromEntries(d.opds_entries.map((e) => [e.key, d.opds_hidden_entries.includes(e.key)])) as Record<string, boolean>,
		seriesCover: d.series_cover,
		homePage: d.home_page ?? 'books'
	});
	let form = $state(fromDisplay(profile.profile.display));
	$effect.pre(() => {
		form = fromDisplay(display);
	});
	const task = new Task();

	const shelfById = $derived(new Map(display.magic_shelves.map((s) => [s.id, s])));
	const labelOf = $derived(new Map(display.opds_entries.map((e) => [e.key, translateServer(e.label)])));
	const systemShelves = $derived(display.magic_shelves.filter((s) => s.kind === 'system'));
	const publicShelves = $derived(display.magic_shelves.filter((s) => s.kind === 'public'));

	function move<T>(list: T[], index: number, delta: number): T[] {
		const target = index + delta;
		if (target < 0 || target >= list.length) return list;
		const next = [...list];
		[next[index], next[target]] = [next[target], next[index]];
		return next;
	}

	function setAll(kind: 'system' | 'public', hidden: boolean) {
		for (const s of display.magic_shelves) if (s.kind === kind) form.hidden[s.id] = hidden;
	}

	const changes = $derived.by(() => {
		const saved = fromDisplay(display);
		const out: ProfileChanges = {};
		if (form.mode !== saved.mode) out.magic_shelf_order_mode = form.mode;
		if (form.order.join() !== saved.order.join()) out.magic_shelf_order = [...form.order];
		const hiddenChanged = (kind: 'system' | 'public') =>
			display.magic_shelves.some((s) => s.kind === kind && !!form.hidden[s.id] !== s.hidden);
		if (hiddenChanged('system')) {
			out.hidden_system_shelves = systemShelves.filter((s) => form.hidden[s.id] && s.template_key).map((s) => s.template_key!);
		}
		if (hiddenChanged('public')) out.hidden_public_shelves = publicShelves.filter((s) => form.hidden[s.id]).map((s) => s.id);
		if (form.opdsOrder.join() !== saved.opdsOrder.join()) out.opds_root_order = [...form.opdsOrder];
		if (Object.entries(form.opdsHidden).some(([k, v]) => v !== saved.opdsHidden[k])) {
			out.opds_hidden_entries = Object.entries(form.opdsHidden).filter(([, v]) => v).map(([k]) => k);
		}
		if (form.seriesCover !== saved.seriesCover) out.series_cover = form.seriesCover;
		if (form.homePage !== saved.homePage) out.home_page = form.homePage;
		return out;
	});
	const dirty = $derived(Object.keys(changes).length > 0);

	async function save(e: SubmitEvent) {
		e.preventDefault();
		const updated = await task.run(() => auth.updateProfile(changes), 'Display preferences saved.');
		if (!updated) return;
		onupdated(updated);
		if (session.user) session.user.home_page = form.homePage;
		// The sidebar lists magic shelves in the order GET /magic-shelves returns, which follows these settings.
		try {
			session.magicShelves = (await shelves.magic.list()).items;
		} catch {
			/* the sidebar catches up on the next full load */
		}
	}
</script>

<form onsubmit={save}>
	<Section title="Display" description="How magic shelves are ordered and shown, which cover stands for a series, and what your OPDS catalog lists">
		{#snippet actions()}
			<button class="btn-primary" disabled={!dirty || task.busy}>{task.busy ? 'Saving…' : 'Save display'}</button>
		{/snippet}
		{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
		{#if task.done && !dirty}<Notice kind="success">{task.done}</Notice>{/if}

		<div class="grid grid-cols-1 gap-8 lg:grid-cols-2">
			<div>
				<p class="eyebrow mb-2">Magic shelves</p>
				<label class="text-sm">Order in the sidebar<WikiHelp label="Order in the sidebar" />
					<select class="input mt-1" bind:value={form.mode}>
						{#each display.magic_shelf_order_modes as mode (mode)}<option value={mode}>{MODE_LABELS[mode] ?? mode}</option>{/each}
					</select>
				</label>
				{#if !display.magic_shelves.length}
					<p class="mt-3 text-sm text-muted">You have no magic shelves yet.</p>
				{:else if form.mode === 'manual'}
					<ol class="mt-3 divide-y divide-line rounded-md border border-line">
						{#each form.order as id, i (id)}
							{@const shelf = shelfById.get(id)}
							{#if shelf}
								<li class="flex items-center gap-2 px-3 py-1.5 text-sm {form.hidden[id] ? 'opacity-50' : ''}">
									<span class="w-5 text-center">{shelf.icon ?? '🪄'}</span>
									<span class="min-w-0 flex-1 truncate">{shelf.name}</span>
									<button type="button" class="btn-ghost px-2" disabled={i === 0} aria-label="Move {shelf.name} up"
										onclick={() => (form.order = move(form.order, i, -1))}>↑</button>
									<button type="button" class="btn-ghost px-2" disabled={i === form.order.length - 1} aria-label="Move {shelf.name} down"
										onclick={() => (form.order = move(form.order, i, 1))}>↓</button>
								</li>
							{/if}
						{/each}
					</ol>
				{/if}

				{#each [{ kind: 'system' as const, title: 'Built-in shelves', list: systemShelves }, { kind: 'public' as const, title: "Other readers' public shelves", list: publicShelves }] as group (group.kind)}
					{#if group.list.length}
						<div class="mt-5">
							<div class="flex flex-wrap items-center gap-2">
								<p class="eyebrow">{group.title}</p>
								<span class="ml-auto flex gap-1">
									<button type="button" class="btn-ghost text-xs" onclick={() => setAll(group.kind, false)}>Show all</button>
									<button type="button" class="btn-ghost text-xs" onclick={() => setAll(group.kind, true)}>Hide all</button>
								</span>
							</div>
							{#each group.list as shelf (shelf.id)}
								<Toggle label="{shelf.icon ?? ''} {shelf.name}"
									bind:checked={() => !form.hidden[shelf.id], (on) => (form.hidden[shelf.id] = !on)} />
							{/each}
						</div>
					{/if}
				{/each}
			</div>

			<div>
				<p class="eyebrow mb-2">Home page</p>
				<label class="text-sm">Page the app opens on<WikiHelp label="Page the app opens on" />
					<select class="input mt-1" bind:value={form.homePage}>
						{#each HOME_PAGES.filter((o) => !o.key || session.user?.sidebar[o.key] !== false || o.value === form.homePage) as option (option.value)}<option value={option.value}>{option.label}</option>{/each}
					</select>
				</label>
				<p class="mt-1 mb-6 text-xs text-subtle">Used when you open CWA or sign in. The stacks link still shows the whole library.</p>

				<p class="eyebrow mb-2">Series</p>
				<label class="text-sm">Cover shown for each series<WikiHelp label="Cover shown for each series" />
					<select class="input mt-1" bind:value={form.seriesCover}>
						{#each display.series_cover_options as option (option.key)}<option value={option.key}>{translateServer(option.label)}</option>{/each}
					</select>
				</label>
				<p class="mt-1 mb-6 text-xs text-subtle">"Whole number" skips novellas like 2.5 and prequels numbered 0. When every book qualifying is read, the first one is shown.</p>

				<p class="eyebrow mb-2">OPDS catalog</p>
				<p class="mb-2 text-xs text-subtle">The entries e-reader apps see at the top of your OPDS feed, in this order.</p>
				<ol class="divide-y divide-line rounded-md border border-line">
					{#each form.opdsOrder as key, i (key)}
						<li class="flex items-center gap-2 px-3 py-1.5 text-sm">
							<label class="flex min-w-0 flex-1 items-center gap-2 {form.opdsHidden[key] ? 'text-subtle line-through' : ''}">
								<input type="checkbox" checked={!form.opdsHidden[key]} onchange={(e) => (form.opdsHidden[key] = !e.currentTarget.checked)}
									aria-label="Show {labelOf.get(key) ?? key}" />
								<span class="min-w-0">{labelOf.get(key) ?? key}</span>
							</label>
							<button type="button" class="btn-ghost px-2" disabled={i === 0} aria-label="Move up"
								onclick={() => (form.opdsOrder = move(form.opdsOrder, i, -1))}>↑</button>
							<button type="button" class="btn-ghost px-2" disabled={i === form.opdsOrder.length - 1} aria-label="Move down"
								onclick={() => (form.opdsOrder = move(form.opdsOrder, i, 1))}>↓</button>
						</li>
					{/each}
				</ol>
				<button type="button" class="btn-ghost mt-2 text-xs"
					onclick={() => { form.opdsOrder = display.opds_entries.map((e) => e.key); }}>Reset to default order</button>
			</div>
		</div>
	</Section>
</form>
