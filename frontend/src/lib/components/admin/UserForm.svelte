<script lang="ts">
	import { sidebarKeys, sidebarLabel } from '$lib/labels';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { invalidateAll } from '$app/navigation';
	import { base } from '$app/paths';
	import { admin as adminApi, adminUserTable, type AdminUser, type UserChanges, type UserTableOptions } from '$lib/api/admin';
	import { Task } from '$lib/task.svelte';
	import ChildFields from './ChildFields.svelte';
	import Notice from './Notice.svelte';
	import Section from './Section.svelte';
	import TagPicker from './TagPicker.svelte';
	import Toggle from './Toggle.svelte';

	// `admin` shows roles and restrictions; a profile page leaves them out.
	let { account, admin = false }: { account: AdminUser; admin?: boolean } = $props();

	const ROLE_LABELS: Record<keyof AdminUser['role'], string> = {
		admin: 'Administrator',
		download: 'Download books',
		viewer: 'Read in browser',
		upload: 'Upload books',
		edit: 'Edit metadata',
		delete_books: 'Delete books',
		edit_shelfs: 'Edit public shelves',
		passwd: 'Change own password'
	};

	const initial = () => ({
		name: account.name,
		email: account.email,
		password: '',
		kindle_mail: account.kindle_mail,
		kindle_mail_subject: account.kindle_mail_subject,
		kobo_only_shelves_sync: account.kobo_only_shelves_sync,
		kobo_sync_public_shelves: account.kobo_sync_public_shelves,
		roles: { ...account.role },
		sidebar: { ...account.sidebar },
		is_child: account.is_child,
		libraries: [...account.libraries],
		approvers: [...account.approvers],
		check_uploads: account.check_uploads,
		allowed_tags: [...account.allowed_tags],
		denied_tags: [...account.denied_tags]
	});
	let form = $state(initial());
	const save = new Task();
	let options = $state<UserTableOptions | null>(null);
	if (admin) adminUserTable.options().then((r) => (options = r)).catch(() => {});

	const sameIds = (a: number[], b: number[]) => a.length === b.length && a.every((i) => b.includes(i));
	const sameList = (a: string[], b: string[]) => a.join('\u0000') === b.join('\u0000');

	function changes(): UserChanges {
		const out: UserChanges = {};
		for (const key of ['name', 'email', 'kindle_mail', 'kindle_mail_subject'] as const) {
			if (form[key] !== account[key]) out[key] = form[key];
		}
		if (form.password) out.password = form.password;
		if (form.kobo_only_shelves_sync !== account.kobo_only_shelves_sync)
			out.kobo_only_shelves_sync = form.kobo_only_shelves_sync;
		if (form.kobo_sync_public_shelves !== account.kobo_sync_public_shelves)
			out.kobo_sync_public_shelves = form.kobo_sync_public_shelves;
		const roles = Object.fromEntries(Object.entries(form.roles).filter(([k, v]) => v !== account.role[k as keyof AdminUser['role']]));
		if (admin && Object.keys(roles).length) out.roles = roles;
		const sidebar = Object.fromEntries(Object.entries(form.sidebar).filter(([k, v]) => v !== account.sidebar[k as keyof AdminUser['sidebar']]));
		if (Object.keys(sidebar).length) out.sidebar = sidebar;
		if (admin) {
			if (form.is_child !== account.is_child) out.is_child = form.is_child;
			if (form.is_child) {
				if (!sameIds(form.libraries, account.libraries)) out.libraries = [...form.libraries];
				if (!sameIds(form.approvers, account.approvers)) out.approvers = [...form.approvers];
				if (form.check_uploads !== account.check_uploads) out.check_uploads = form.check_uploads;
			}
			if (!sameList(form.allowed_tags, account.allowed_tags)) out.allowed_tags = form.allowed_tags;
			if (!sameList(form.denied_tags, account.denied_tags)) out.denied_tags = form.denied_tags;
		}
		return out;
	}

	const dirty = $derived(Object.keys(changes()).length > 0);

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		const updated = await save.run(() => adminApi.users.update(account.id, changes()), 'Saved.');
		if (updated) {
			account = updated;
			form = initial();
			invalidateAll();
		}
	}
</script>

<form onsubmit={submit}>
	<Section title={account.name} description={account.anonymous ? 'The Guest account used for anonymous browsing' : `Account #${account.id}`}>
		{#snippet actions()}
			<button class="btn-primary" disabled={!dirty || save.busy}>{save.busy ? 'Saving…' : 'Save changes'}</button>
		{/snippet}
		{#if save.error}<Notice kind="error">{save.error}</Notice>{/if}
		{#if save.done && !dirty}<Notice kind="success">{save.done}</Notice>{/if}

		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<label class="text-sm">Username<WikiHelp label="Username" /><input class="input mt-1" bind:value={form.name} disabled={account.anonymous} required /></label>
			<label class="text-sm">E-mail<WikiHelp label="E-mail" /><input class="input mt-1" type="email" bind:value={form.email} /></label>
			{#if !account.anonymous}
				<label class="text-sm">New password<WikiHelp label="New password" />
					<input class="input mt-1" type="password" bind:value={form.password} autocomplete="new-password" placeholder="Leave empty to keep" />
				</label>
			{/if}
			<label class="text-sm">E-reader e-mail (Send to Kindle)<WikiHelp label="E-reader e-mail (Send to Kindle)" /><input class="input mt-1" type="text" inputmode="email" placeholder="My Paperwhite <name@kindle.com>, other@kindle.com" bind:value={form.kindle_mail} /></label>
			<label class="text-sm sm:col-span-2">E-reader mail subject<WikiHelp label="E-reader mail subject" /><input class="input mt-1" bind:value={form.kindle_mail_subject} /></label>
		</div>
		<div class="mt-3 max-w-md">
			<Toggle bind:checked={form.kobo_only_shelves_sync} label="Kobo: sync only selected shelves" />
			<Toggle
				bind:checked={form.kobo_sync_public_shelves}
				label="Kobo: also sync public shelves"
				hint="Public shelves whose owner turned on Sync with Kobo."
			/>
		</div>
	</Section>

	{#if admin}
		<Section title="Permissions" description="What this reader may do in the library">
			<div class="grid grid-cols-1 gap-x-8 sm:grid-cols-2">
				{#each Object.keys(ROLE_LABELS) as role (role)}
					<Toggle bind:checked={form.roles[role as keyof AdminUser['role']]} label={ROLE_LABELS[role as keyof AdminUser['role']]}
						disabled={account.anonymous && ['admin', 'passwd', 'edit_shelfs'].includes(role)} />
				{/each}
			</div>
		</Section>
	{/if}

	<Section title="Visible in the sidebar" description="Which browse lists and views appear">
		<div class="grid grid-cols-1 gap-x-8 sm:grid-cols-2 lg:grid-cols-3">
			{#each sidebarKeys(Object.keys(form.sidebar), form.roles.admin) as key (key)}
				<Toggle bind:checked={form.sidebar[key as keyof AdminUser['sidebar']]} label={sidebarLabel(key)} />
			{/each}
		</div>
	</Section>

	{#if admin}
		<Section title={account.anonymous ? 'What guests see' : 'Adult or child'} description="Applies here, in OPDS and in KOReader and Kobo sync">
			{#if form.roles.admin}
				<p class="text-sm text-muted">Administrators see every book, so this account can’t be a child’s.</p>
			{:else}
				<Toggle bind:checked={form.is_child} label={account.anonymous ? 'Only the libraries ticked here' : 'This is a child’s account'}
					hint={account.anonymous
						? 'Guests see those books and nothing that hints at more.'
						: 'It sees its own library, which starts empty, and the shared ones ticked here. Nothing hints at other books or libraries, and it can’t edit or delete any.'} />
				{#if form.is_child !== account.is_child && !account.anonymous}
					<p class="mb-3 text-xs text-muted">
						{form.is_child
							? `${account.name}’s library starts again, empty. No book is deleted.`
							: `${account.name} gets an adult’s library, which starts with every book.`}
					</p>
				{/if}
				{#if form.is_child && options}
					<div class="mt-3">
						<ChildFields bind:access={form.libraries} bind:approvers={form.approvers} bind:checkUploads={form.check_uploads} libraries={options.libraries}
							adults={options.adults.filter((a) => a.id !== account.id)} guest={account.anonymous} />
					</div>
				{/if}
			{/if}
		</Section>
		<Section title="Restrictions" description="Leave both empty for no restriction. They apply on top of the libraries">
			<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
				<div class="text-sm">Only show books tagged<WikiHelp label="Only show books tagged" /><div class="mt-1"><TagPicker label="Only show books tagged" bind:values={form.allowed_tags} /></div></div>
				<div class="text-sm">Hide books tagged<WikiHelp label="Hide books tagged" /><div class="mt-1"><TagPicker label="Hide books tagged" bind:values={form.denied_tags} /></div></div>
			</div>
		</Section>
	{/if}
</form>
