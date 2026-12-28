<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { roleLabel } from '$lib/labels';
	import { base } from '$app/paths';
	import { goto, invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import Pager from '$lib/components/Pager.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import ChildFields from '$lib/components/admin/ChildFields.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import UserBulkPanel from '$lib/components/admin/UserBulkPanel.svelte';
	import { admin, adminUserTable, type AdminUser, type BulkDeleteResult, type UserSortColumn } from '$lib/api/admin';
	import { withParams } from '$lib/paging';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();

	let q = $state(data.q);
	let creating = $state(false);
	const blank = () => ({ name: '', email: '', password: '', is_child: false, libraries: [] as number[], approvers: [] as number[], check_uploads: true });
	let draft = $state(blank());
	const create = new Task();
	const removal = new Task();

	// Selection survives paging and sorting; it is cleared after a delete.
	let selected = $state<number[]>([]);
	let editing = $state(false);
	let confirmDelete = $state(false);
	let deleteResult = $state<BulkDeleteResult | null>(null);
	let notice = $state('');

	const meId = $derived(data.options?.current_user_id ?? null);
	const items = $derived(data.users.items);
	const allOnPage = $derived(items.length > 0 && items.every((u) => selected.includes(u.id)));
	const selectedNames = $derived(
		selected.map((id) => items.find((u) => u.id === id)?.name ?? `#${id}`)
	);

	function search(e: SubmitEvent) {
		e.preventDefault();
		goto(withParams(page.url, { q: q.trim() || null, page: null }), { keepFocus: true });
	}

	function sortBy(column: UserSortColumn) {
		const order = data.sort === column && data.order === 'asc' ? 'desc' : 'asc';
		goto(withParams(page.url, { sort: column === 'id' ? null : column, order: order === 'asc' ? null : order, page: null }), {
			keepFocus: true,
			noScroll: true
		});
	}
	const ariaSort = (column: UserSortColumn) =>
		data.sort === column ? (data.order === 'asc' ? 'ascending' : 'descending') : 'none';

	function toggle(id: number) {
		selected = selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id];
	}
	function toggleAll() {
		const ids = items.map((u) => u.id);
		selected = allOnPage ? selected.filter((id) => !ids.includes(id)) : [...new Set([...selected, ...ids])];
	}

	async function submitNew(e: SubmitEvent) {
		e.preventDefault();
		const user = await create.run(() => admin.users.create({
			name: draft.name,
			email: draft.email,
			password: draft.password,
			...(draft.is_child ? { is_child: true, libraries: draft.libraries, approvers: draft.approvers, check_uploads: draft.check_uploads } : {})
		}));
		if (user) {
			draft = blank();
			creating = false;
			goto(`${base}/admin/users/${user.id}`);
		}
	}

	async function applied(users: AdminUser[]) {
		notice = `Saved changes for ${users.length} user${users.length === 1 ? '' : 's'}.`;
		await invalidateAll();
	}

	async function deleteSelected() {
		deleteResult = null;
		const result = await removal.run(() => adminUserTable.bulkDelete(selected));
		if (!result) return;
		deleteResult = result;
		selected = selected.filter((id) => !result.deleted.includes(id));
		if (!selected.length) editing = false;
		await invalidateAll();
	}

	const roleNames = (u: AdminUser) =>
		Object.entries(u.role)
			.filter(([, on]) => on)
			.map(([key]) => key);

	// Name is always shown; the rest can be hidden. Choices are stored per admin, like the
	// classic user table (view_settings.useredit), so old "true"/"false" strings are accepted.
	const COLUMNS: { key: UserSortColumn; label: string; shown: boolean }[] = [
		{ key: 'email', label: 'E-mail', shown: true },
		{ key: 'kindle_mail', label: 'eReader e-mail', shown: false },
		{ key: 'role', label: 'Roles', shown: true },
		{ key: 'locale', label: 'Locale', shown: true },
		{ key: 'default_language', label: 'Books in', shown: true },
		{ key: 'kobo_only_shelves_sync', label: 'Kobo shelf sync', shown: false }
	];
	let stored = $state<Record<string, boolean | string>>({});
	$effect.pre(() => {
		stored = { ...data.columns };
	});
	const isShown = (key: string, fallback: boolean) => {
		const v = stored[key];
		return v === undefined ? fallback : v === true || v === 'true';
	};
	const visible = $derived(COLUMNS.filter((c) => isShown(c.key, c.shown)));
	const columnsTask = new Task();
	function setColumn(key: string, on: boolean) {
		stored = { ...stored, [key]: on };
		const all = Object.fromEntries(COLUMNS.map((c) => [c.key, isShown(c.key, c.shown)]));
		columnsTask.run(() => adminUserTable.saveColumns(all));
	}
</script>

<svelte:head><title>Users · Admin</title></svelte:head>

<Section title="Readers" description="{data.users.total} account{data.users.total === 1 ? '' : 's'} with access to this library">
	{#snippet actions()}
		<form onsubmit={search} class="flex gap-2">
			<input class="input w-full sm:w-48" type="search" placeholder="Name or e-mail" bind:value={q} aria-label="Search users" />
		</form>
		<details class="relative hidden sm:block">
			<summary class="btn-outline cursor-pointer list-none">Columns</summary>
			<div class="absolute right-0 z-20 mt-1 w-52 rounded-md border border-line bg-surface p-2 shadow-card" role="group" aria-label="Visible columns">
				{#each COLUMNS as col (col.key)}
					<label class="flex items-center gap-2 rounded px-2 py-1 text-sm hover:bg-surface-2">
						<input type="checkbox" checked={isShown(col.key, col.shown)} onchange={(e) => setColumn(col.key, e.currentTarget.checked)} />
						{col.label}
					</label>
				{/each}
				{#if columnsTask.error}<p class="px-2 pt-1 text-xs text-danger">{columnsTask.error}</p>{/if}
			</div>
		</details>
		<button class="btn-primary" onclick={() => (creating = !creating)}>{creating ? 'Close' : 'Add user'}</button>
	{/snippet}

	{#if creating}
		<form onsubmit={submitNew} class="mb-6 grid grid-cols-1 gap-3 rounded-md border border-line bg-surface-2 p-4 sm:grid-cols-3">
			{#if create.error}<div class="sm:col-span-3"><Notice kind="error">{create.error}</Notice></div>{/if}
			<label class="text-sm">Username<WikiHelp label="Username" /><input class="input mt-1" required bind:value={draft.name} autocomplete="off" /></label>
			<label class="text-sm">E-mail<WikiHelp label="E-mail" /><input class="input mt-1" type="email" required bind:value={draft.email} autocomplete="off" /></label>
			<label class="text-sm">Password<WikiHelp label="Password" /><input class="input mt-1" type="password" required bind:value={draft.password} autocomplete="new-password" /></label>
			<div class="sm:col-span-3">
				<Toggle bind:checked={draft.is_child} label="This is a child’s account"
					hint="They see only their own library, which starts empty, and the shared ones you tick." />
				{#if draft.is_child && data.options}
					<div class="mb-2 mt-3">
						<ChildFields bind:access={draft.libraries} bind:approvers={draft.approvers} bind:checkUploads={draft.check_uploads} libraries={data.options.libraries} adults={data.options.adults} />
					</div>
				{/if}
			</div>
			<div class="sm:col-span-3">
				<button class="btn-primary" disabled={create.busy}>{create.busy ? 'Creating…' : 'Create user'}</button>
				<span class="ml-3 text-xs text-subtle">New users get the default permissions and views from Settings › View defaults.</span>
			</div>
		</form>
	{/if}

	{#if notice}<Notice kind="success">{notice}</Notice>{/if}
	{#if removal.error}<Notice kind="error">{removal.error}</Notice>{/if}
	{#if deleteResult}
		{#if deleteResult.deleted.length}
			<Notice kind="success">Deleted {deleteResult.deleted.length} user{deleteResult.deleted.length === 1 ? '' : 's'}.</Notice>
		{/if}
		{#each deleteResult.errors as err (err.id)}
			<Notice kind="error">{err.name ?? `#${err.id}`}: {err.message}</Notice>
		{/each}
	{/if}
	{#if !data.options}
		<Notice kind="error">The bulk edit choices could not be loaded; editing selected users is unavailable.</Notice>
	{/if}

	<!-- Selection bar -->
	<div class="sticky top-0 z-10 mb-3 flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface/95 px-3 py-2 text-sm backdrop-blur">
		<label class="flex items-center gap-2">
			<input type="checkbox" checked={allOnPage} onchange={toggleAll} disabled={!items.length} aria-label="Select all on this page" />
			<span>{selected.length ? `${selected.length} selected` : 'Select users'}</span>
		</label>
		{#if selected.length}
			<button class="btn-ghost text-xs" onclick={() => (selected = [])}>Clear</button>
			<span class="ml-auto flex flex-wrap gap-2">
				<button class="ns-btn ns-btn-brass" disabled={!data.options} onclick={() => { editing = !editing; notice = ''; }}>
					{editing ? 'Hide editor' : 'Edit selected'}
				</button>
				<button class="btn-outline text-danger" disabled={removal.busy} onclick={() => (confirmDelete = true)}>
					{removal.busy ? 'Deleting…' : 'Delete'}
				</button>
			</span>
		{/if}
	</div>

	{#if editing && selected.length && data.options}
		<div class="mb-4">
			<UserBulkPanel options={data.options} {selected} onapplied={applied} onclose={() => (editing = false)} />
		</div>
	{/if}

	{#if !items.length}
		<p class="py-8 text-center text-sm text-muted">{data.q ? `No users match “${data.q}”.` : 'No users yet.'}</p>
	{:else}
		<!-- Phone: cards -->
		<ul class="divide-y divide-line sm:hidden">
			{#each items as user (user.id)}
				<li class="flex items-start gap-3 py-3">
					<input type="checkbox" class="mt-1.5" checked={selected.includes(user.id)} onchange={() => toggle(user.id)}
						aria-label="Select {user.name}" />
					<a href="{base}/admin/users/{user.id}" class="min-w-0 flex-1">
						<span class="block truncate font-serif text-lg">{user.name}{#if user.id === meId}<span class="ml-2 text-xs text-subtle">(you)</span>{/if}</span>
						<span class="block truncate text-sm text-muted">{user.email}</span>
						<span class="mt-1 flex flex-wrap gap-1">
							{#if user.anonymous}<span class="chip">guest</span>{/if}
							{#each roleNames(user) as role (role)}
								<span class="chip {role === 'admin' ? 'border-accent text-accent' : ''}">{roleLabel(role)}</span>
							{/each}
						</span>
					</a>
				</li>
			{/each}
		</ul>

		<!-- Wider screens: sortable table -->
		<div class="hidden overflow-x-auto sm:block">
			<table class="w-full text-left text-sm">
				<thead class="border-b border-line text-xs text-subtle">
					<tr>
						<th class="w-8 py-2"><span class="sr-only">Select</span></th>
						{#each [{ key: 'name' as UserSortColumn, label: 'Name' }, ...visible] as col (col.key)}
							<th class="py-2 pr-3 font-normal" aria-sort={ariaSort(col.key)}>
								<button class="hover:text-fg {data.sort === col.key ? 'text-accent' : ''}" onclick={() => sortBy(col.key)}>
									{col.label}{data.sort === col.key ? (data.order === 'asc' ? ' ↑' : ' ↓') : ''}
								</button>
							</th>
						{/each}
					</tr>
				</thead>
				<tbody class="divide-y divide-line">
					{#each items as user (user.id)}
						<tr class="hover:bg-surface-2 {selected.includes(user.id) ? 'bg-surface-2' : ''}">
							<td class="py-2">
								<input type="checkbox" checked={selected.includes(user.id)} onchange={() => toggle(user.id)} aria-label="Select {user.name}" />
							</td>
							<td class="py-2 pr-3">
								<a class="font-serif text-base hover:text-accent" href="{base}/admin/users/{user.id}">{user.name}</a>
								{#if user.id === meId}<span class="ml-1 text-xs text-subtle">(you)</span>{/if}
								{#if user.anonymous}<span class="chip ml-1">guest</span>{/if}
							</td>
							{#each visible as col (col.key)}
								{#if col.key === 'role'}
									<td class="py-2 pr-3">
										<span class="flex flex-wrap gap-1">
											{#each roleNames(user) as role (role)}
												<span class="chip {role === 'admin' ? 'border-accent text-accent' : ''}">{roleLabel(role)}</span>
											{/each}
										</span>
									</td>
								{:else if col.key === 'kobo_only_shelves_sync'}
									<td class="py-2 pr-3 text-muted">{user.kobo_only_shelves_sync ? 'Selected shelves' : 'All books'}</td>
								{:else}
									<td class="max-w-56 truncate py-2 pr-3 text-muted">{String(user[col.key as 'email' | 'kindle_mail' | 'locale' | 'default_language'] ?? '')}</td>
								{/if}
							{/each}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
	<Pager page={data.users.page} pages={data.users.pages} />
</Section>

<ConfirmDialog bind:open={confirmDelete} title="Delete {selected.length} user{selected.length === 1 ? '' : 's'}?" confirmLabel="Delete" danger onconfirm={deleteSelected}>
	<p>Their shelves, reading status, downloads and Kobo sync state are removed too. This can't be undone.</p>
	<p class="mt-2 break-words text-fg">{selectedNames.join(', ')}</p>
	{#if meId !== null && selected.includes(meId)}<p class="mt-2">Your own account will be skipped.</p>{/if}
</ConfirmDialog>
