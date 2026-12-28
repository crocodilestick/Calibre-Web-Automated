<script lang="ts">
	import { roleLabel, sidebarKeys, sidebarLabel } from '$lib/labels';
	import { languageName, WEBLATE } from '$lib/i18n';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { base } from '$app/paths';
	import { invalidate } from '$app/navigation';
	import { auth, type ProfileChanges, type UserProfile } from '$api';
	import { avatars, type MyAvatar } from '$api';
	import AvatarEditor from '$lib/components/AvatarEditor.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import LibrarySection from '$lib/components/settings/LibrarySection.svelte';
	import KoboSection from '$lib/components/settings/KoboSection.svelte';
	import HardcoverSection from '$lib/components/settings/HardcoverSection.svelte';
	import HighlightsSection from '$lib/components/settings/HighlightsSection.svelte';
	import LinkedAccountsSection from '$lib/components/settings/LinkedAccountsSection.svelte';
	import NotificationsSection from '$lib/components/settings/NotificationsSection.svelte';
	import DisplaySection from '$lib/components/settings/DisplaySection.svelte';
	import AppearanceSection from '$lib/components/settings/AppearanceSection.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();

	// Profile picture (classic user_profiles.json): everyone sees theirs, only admins set them.
	let avatar = $state<MyAvatar | null>(null);
	$effect(() => {
		if (data.profile) avatars.me().then((r) => (avatar = r)).catch(() => (avatar = null));
	});

	// The loaded profile; replaced by each PATCH answer (which carries no options).
	let current = $state<UserProfile | null>(null);
	$effect.pre(() => {
		current = data.profile;
	});
	const options = $derived(data.profile?.options ?? { locales: [], languages: [] });
	const roles = $derived(Object.entries(data.user.role).filter(([, on]) => on).map(([r]) => roleLabel(r)));

	const NOTICES = [
		{ value: 'count', label: 'Number##how many are waiting' },
		{ value: 'dot', label: 'Dot' },
		{ value: 'off', label: 'Nothing' }
	] as const;

	const fromProfile = (p: UserProfile) => ({
		name: p.name,
		email: p.profile.email,
		kindle_mail: p.profile.kindle_mail,
		kindle_mail_subject: p.profile.kindle_mail_subject,
		locale: p.locale,
		default_language: p.profile.default_language,
		auto_send_enabled: p.profile.auto_send_enabled,
		allow_additional_ereader_emails: p.profile.allow_additional_ereader_emails,
		sidebar_notices: p.sidebar_notices ?? 'count',
		sidebar: { ...p.profile.sidebar }
	});
	type Form = ReturnType<typeof fromProfile>;
	let form = $state<Form | null>(null);
	$effect.pre(() => {
		form = data.profile ? fromProfile(data.profile) : null;
	});

	function changes(): ProfileChanges {
		if (!current || !form) return {};
		const saved = fromProfile(current);
		const out: ProfileChanges = {};
		const keys = ['name', 'email', 'kindle_mail', 'kindle_mail_subject', 'locale', 'default_language',
			'auto_send_enabled', 'allow_additional_ereader_emails', 'sidebar_notices'] as const;
		for (const key of keys) {
			if (form[key] !== saved[key]) (out as Record<string, unknown>)[key] = form[key];
		}
		if (!current.profile.can_rename) delete out.name;
		const sidebar = Object.fromEntries(Object.entries(form.sidebar).filter(([k, v]) => v !== saved.sidebar[k]));
		if (Object.keys(sidebar).length) out.sidebar = sidebar;
		return out;
	}
	const dirty = $derived(Object.keys(changes()).length > 0);

	const save = new Task();
	async function submitProfile(e: SubmitEvent) {
		e.preventDefault();
		const updated = await save.run(() => auth.updateProfile(changes()), 'Profile saved.');
		if (updated) {
			current = updated;
			form = fromProfile(updated);
			invalidate('app:session'); // name, locale and sidebar live in the session
		}
	}

	// The Kobo / Hardcover / OAuth sections save on their own; keep the main form's unsaved edits.
	function extrasUpdated(updated: UserProfile) {
		current = updated;
	}

	let pw = $state({ current: '', next: '', confirm: '' });
	const pwTask = new Task();
	const mismatch = $derived(pw.confirm !== '' && pw.next !== pw.confirm);
	async function submitPassword(e: SubmitEvent) {
		e.preventDefault();
		if (pw.next !== pw.confirm) return;
		const ok = await pwTask.run(
			() => auth.updateProfile({ current_password: pw.current, new_password: pw.next }),
			'Password changed.'
		);
		if (ok) pw = { current: '', next: '', confirm: '' };
	}
</script>

<svelte:head><title>{data.user.role.admin ? 'Profile' : 'Your settings'}</title></svelte:head>

<div class="mx-auto max-w-4xl">
	<header class="mb-6 flex items-center gap-4">
		{#if avatar}
			<AvatarEditor username="me" self name={current?.name ?? data.user.name} bind:image={avatar.image} canEdit={avatar.can_edit} />
		{/if}
		<div class="min-w-0">
			<p class="text-xs font-semibold tracking-[0.2em] text-subtle uppercase">{data.user.role.admin ? 'Profile' : 'Your settings'}</p>
			<h1 class="font-serif text-4xl break-words">{current?.name ?? data.user.name}</h1>
			<div class="mt-2 flex flex-wrap gap-1">{#each roles as r (r)}<span class="chip">{r}</span>{/each}</div>
		</div>
	</header>

	{#if !current || !form}
		<Section title="Profile">
			<Notice>You are browsing as a guest. Sign in to edit a profile.</Notice>
			<a class="btn-outline" href="{base}/login">Sign in</a>
		</Section>
	{:else}
		<form onsubmit={submitProfile}>
			<Section title="Profile" description="How you sign in and where books are sent">
				{#snippet actions()}
					<button class="btn-primary" disabled={!dirty || save.busy}>{save.busy ? 'Saving…' : 'Save changes'}</button>
				{/snippet}
				{#if save.error}<Notice kind="error">{save.error}</Notice>{/if}
				{#if save.done && !dirty}<Notice kind="success">{save.done}</Notice>{/if}

				<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
					<label class="text-sm">Username<WikiHelp label="Username" />
						<input class="input mt-1" bind:value={form.name} disabled={!current.profile.can_rename} required autocomplete="username" />
						{#if !current.profile.can_rename}<span class="mt-1 block text-xs text-subtle">Only an administrator can change it.</span>{/if}
					</label>
					<label class="text-sm">E-mail<WikiHelp label="E-mail" /><input class="input mt-1" type="email" bind:value={form.email} required autocomplete="email" /></label>
					<label class="text-sm">E-reader e-mail (Send to Kindle)<WikiHelp label="E-reader e-mail (Send to Kindle)" />
						<input class="input mt-1" bind:value={form.kindle_mail} placeholder="My Paperwhite <name@kindle.com>, other@kindle.com" inputmode="email" />
					</label>
					<label class="text-sm">E-reader mail subject<WikiHelp label="E-reader mail subject" /><input class="input mt-1" bind:value={form.kindle_mail_subject} placeholder="Default subject" /></label>
					<label class="text-sm">Interface language<WikiHelp label="Interface language" />
						<select class="input mt-1" bind:value={form.locale}>
							{#if !options.locales.includes(form.locale)}<option value={form.locale}>{languageName(form.locale)}</option>{/if}
							{#each options.locales as code (code)}<option value={code}>{languageName(code)}</option>{/each}
						</select>
						<span class="mt-1 block text-xs text-subtle">Something reads wrong, or your language is missing? <a class="text-accent hover:underline" href={WEBLATE} target="_blank" rel="noopener noreferrer">Help translate CWA</a>, no coding needed.</span>
					</label>
					<label class="text-sm">Show books in language<WikiHelp label="Show books in language" />
						<select class="input mt-1" bind:value={form.default_language}>
							<option value="all">All languages</option>
							{#each options.languages as lang (lang.code)}<option value={lang.code}>{lang.name}</option>{/each}
						</select>
					</label>
				</div>
				<div class="mt-3 grid grid-cols-1 gap-x-8 sm:grid-cols-2">
					<Toggle bind:checked={form.auto_send_enabled} label="Auto-send new books to my e-reader" />
					<Toggle bind:checked={form.allow_additional_ereader_emails} label="Allow extra addresses when sending" />
				</div>
			</Section>

			<Section title="Visible in the sidebar" description="Which browse lists and views appear for you">
				{#snippet actions()}
					<button class="btn-outline" disabled={!dirty || save.busy}>{save.busy ? 'Saving…' : 'Save'}</button>
				{/snippet}
				<div class="grid grid-cols-1 gap-x-8 sm:grid-cols-2 lg:grid-cols-3">
					{#each sidebarKeys(Object.keys(form.sidebar), data.user.role.admin) as key (key)}
						<Toggle bind:checked={form.sidebar[key]} label={sidebarLabel(key)} />
					{/each}
				</div>
				{#if data.user.role.admin}
					<fieldset class="mt-4 border-t border-line pt-4">
						<legend class="sr-only">When something waits in Review or Duplicates</legend>
						<div class="flex flex-wrap items-center justify-between gap-3">
							<div class="min-w-0 text-sm"><span aria-hidden="true">When something waits in Review or Duplicates</span><WikiHelp label="When something waits in Review or Duplicates" />
								<span class="block text-xs text-subtle">Shown beside their links</span>
							</div>
							<div class="inline-flex rounded-card border border-line p-0.5 text-sm">
								{#each NOTICES as n (n.value)}
									{@const on = form.sidebar_notices === n.value}
									<label class="flex cursor-pointer items-center gap-2 rounded-[calc(var(--radius-card)-2px)] px-3 py-1 has-focus-visible:outline-2 has-focus-visible:outline-accent {on ? 'bg-accent text-accent-fg' : 'text-muted hover:text-fg'}">
										<input type="radio" class="sr-only" name="sidebar_notices" value={n.value} bind:group={form.sidebar_notices} />
										{n.label}
										{#if n.value === 'count'}<span class="text-xs tabular-nums {on ? '' : 'text-accent'}" aria-hidden="true">3</span>
										{:else if n.value === 'dot'}<span class="size-2 animate-pulse rounded-full motion-reduce:animate-none {on ? 'bg-accent-fg' : 'bg-accent'}" aria-hidden="true"></span>{/if}
									</label>
								{/each}
							</div>
						</div>
					</fieldset>
				{/if}
			</Section>
		</form>

		<LibrarySection />
		<AppearanceSection />

		<form onsubmit={submitPassword}>
			<Section title="Password" description="Type your current password to set a new one">
				{#if !current.profile.can_change_password}
					<Notice>Your account isn't allowed to change its password. Ask an administrator.</Notice>
				{:else}
					{#if pwTask.error}<Notice kind="error">{pwTask.error}</Notice>{/if}
					{#if pwTask.done}<Notice kind="success">{pwTask.done}</Notice>{/if}
					<input class="sr-only" tabindex="-1" aria-hidden="true" autocomplete="username" value={current.name} readonly />
					<div class="grid grid-cols-1 gap-4 sm:grid-cols-3">
						<label class="text-sm">Current password<WikiHelp label="Current password" />
							<input class="input mt-1" type="password" bind:value={pw.current} required autocomplete="current-password" />
						</label>
						<label class="text-sm">New password<WikiHelp label="New password" />
							<input class="input mt-1" type="password" bind:value={pw.next} required autocomplete="new-password" />
						</label>
						<label class="text-sm">Repeat new password<WikiHelp label="Repeat new password" />
							<input class="input mt-1" type="password" bind:value={pw.confirm} required autocomplete="new-password"
								aria-invalid={mismatch} />
							{#if mismatch}<span class="mt-1 block text-xs text-danger">The passwords don't match.</span>{/if}
						</label>
					</div>
					<div class="mt-4 flex justify-end">
						<button class="btn-primary" disabled={pwTask.busy || !pw.current || !pw.next || pw.next !== pw.confirm}>
							{pwTask.busy ? 'Changing…' : 'Change password'}
						</button>
					</div>
				{/if}
			</Section>
		</form>

		<NotificationsSection admin={data.user.role.admin} />
		<DisplaySection profile={current} onupdated={extrasUpdated} />
		<div id="kobo" class="scroll-mt-24"><KoboSection profile={current} onupdated={extrasUpdated} /></div>
		<Section title="KOReader sync" description="Sync your place with KOReader, Readest and similar apps">
			<a class="btn-outline" href="{base}/settings/koreader">Set up KOReader sync</a>
		</Section>
		<HighlightsSection />
		{#if current.profile.hardcover_supported}
			<HardcoverSection profile={current} onupdated={extrasUpdated} />
		{/if}
		{#if current.profile.oauth_enabled}
			<LinkedAccountsSection profile={current} onupdated={extrasUpdated} />
		{/if}

		{#if data.user.role.admin}
			<p class="text-sm text-muted">Roles and restrictions are managed under <a class="text-accent underline" href="{base}/admin/users/{current.id}">Settings › Users</a>.</p>
		{/if}
	{/if}
</div>
