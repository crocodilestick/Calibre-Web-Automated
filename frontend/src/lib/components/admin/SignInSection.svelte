<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import {
		signInConfig,
		type BasicConfig,
		type ConfigGroup,
		type ConfigSaveResult,
		type ConfigValue,
		type LoginType,
		type OAuthProviderChanges,
		type OAuthProviderConfig,
		type SignInChanges
	} from '$lib/api/admin';
	import { needsHttps } from '$lib/oauth';
	import { Task } from '$lib/task.svelte';
	import { adminHelpers } from '$lib/api/adminHelpers';
	import FieldGrid from './FieldGrid.svelte';
	import PathPicker from './PathPicker.svelte';
	import TestButton from './TestButton.svelte';
	import Notice from './Notice.svelte';
	import Section from './Section.svelte';
	import Toggle from './Toggle.svelte';
	import { inSentence } from '$lib/i18n';

	// Login type, LDAP server settings and OAuth providers, saved together in one PATCH so
	// the server validates the chosen login type against the settings it needs.
	let { config, onsaved }: { config: BasicConfig; onsaved: (result: ConfigSaveResult) => void } = $props();

	type ProviderEdit = Record<string, string> & { client_secret: string };

	const TYPES: { value: LoginType; label: string; hint: string }[] = [
		{ value: 'standard', label: 'Standard', hint: 'Usernames and passwords stored by CWA' },
		{ value: 'ldap', label: 'LDAP', hint: 'Check passwords against a directory server' },
		{ value: 'oauth', label: 'OAuth', hint: 'GitHub, Google or an OpenID Connect provider' }
	];
	const PROVIDER_NAMES: Record<string, string> = { github: 'GitHub', google: 'Google', generic: 'OpenID Connect' };
	const GENERIC_FIELDS: { key: string; label: string; hint?: string }[] = [
		{ key: 'metadata_url', label: 'Metadata URL', hint: '.well-known/openid-configuration; fills in the endpoints' },
		{ key: 'server_url', label: 'Server URL', hint: 'Issuer, used when no metadata URL is given' },
		{ key: 'auth_url', label: 'Authorization URL' },
		{ key: 'token_url', label: 'Token URL' },
		{ key: 'userinfo_url', label: 'Userinfo URL' },
		{ key: 'scope', label: 'Scope' },
		{ key: 'username_mapper', label: 'Username claim' },
		{ key: 'email_mapper', label: 'E-mail claim' },
		{ key: 'login_button', label: 'Login button text' },
		{ key: 'admin_group', label: 'Admin group' }
	];
	const LDAP_LABELS: Record<string, string> = {
		provider_url: 'Server host or IP',
		dn: 'Base DN',
		user_object: 'User object filter',
		openldap: 'OpenLDAP server',
		cacert_path: 'CA certificate path',
		cert_path: 'Certificate path',
		key_path: 'Key path',
		service_password_set: 'Service account password',
		member_user_object: 'Member user filter (blank to skip)'
	};
	const LDAP_PATHS: { key: string; label: string }[] = [
		{ key: 'cacert_path', label: 'CA certificate' },
		{ key: 'cert_path', label: 'Certificate' },
		{ key: 'key_path', label: 'Key' }
	];
	let ldapPicker = $state<{ open: boolean; key: string; label: string }>({ open: false, key: '', label: '' });
	const LDAP_ENCRYPTION = ['None', 'TLS', 'SSL'];
	const LDAP_AUTH = ['Anonymous', 'Unauthenticated', 'Simple'];

	// Encryption and authentication are picked from lists; FieldGrid renders the rest.
	function ldapRest(c: BasicConfig): ConfigGroup {
		const { encryption: _e, authentication: _a, ...rest } = $state.snapshot(c.ldap);
		return rest;
	}

	const providersOf = (c: BasicConfig) => c.oauth.providers as unknown as OAuthProviderConfig[];

	function providerEdits(c: BasicConfig): Record<string, ProviderEdit> {
		const out: Record<string, ProviderEdit> = {};
		for (const p of providersOf(c)) {
			const e: ProviderEdit = { client_id: p.client_id ?? '', client_secret: '' };
			if (p.provider === 'generic') for (const f of GENERIC_FIELDS) e[f.key] = String(p[f.key as keyof OAuthProviderConfig] ?? '');
			out[p.provider] = e;
		}
		return out;
	}

	// Snapshot of the props at mount; reset from the server's answer after each save.
	const initial = (() => config)();
	let saved = $state<BasicConfig>($state.snapshot(initial));
	let loginType = $state<LoginType>(initial.login.type);
	let ldap = $state<ConfigGroup>(ldapRest(initial));
	let ldapEncryption = $state(Number(initial.ldap.encryption ?? 0));
	let ldapAuth = $state(Number(initial.ldap.authentication ?? 0));
	let redirectHost = $state(initial.oauth.redirect_host);
	let groupAdmins = $state(initial.security.oauth_group_admin_management === true);
	let providers = $state<Record<string, ProviderEdit>>(providerEdits(initial));
	const task = new Task();

	function reset(c: BasicConfig) {
		saved = $state.snapshot(c);
		loginType = c.login.type;
		ldap = ldapRest(c);
		ldapEncryption = Number(c.ldap.encryption ?? 0);
		ldapAuth = Number(c.ldap.authentication ?? 0);
		redirectHost = c.oauth.redirect_host;
		groupAdmins = c.security.oauth_group_admin_management === true;
		providers = providerEdits(c);
	}

	function ldapChanges(): Record<string, ConfigValue> {
		const out: Record<string, ConfigValue> = {};
		if (ldapEncryption !== saved.ldap.encryption) out.encryption = ldapEncryption;
		if (ldapAuth !== saved.ldap.authentication) out.authentication = ldapAuth;
		for (const [k, v] of Object.entries(ldap)) {
			if (k.endsWith('_set')) continue;
			if (!(k in saved.ldap)) {
				if (v) out[k] = v; // a password that was typed in
			} else if (v !== saved.ldap[k]) out[k] = v;
		}
		return out;
	}

	function providerChanges(): Record<string, OAuthProviderChanges> {
		const original = providerEdits(saved);
		const out: Record<string, OAuthProviderChanges> = {};
		for (const [name, e] of Object.entries(providers)) {
			const changes: Record<string, string> = {};
			for (const [k, v] of Object.entries(e)) {
				if (k === 'client_secret' ? v !== '' : v !== original[name]?.[k]) changes[k] = v;
			}
			if (Object.keys(changes).length) out[name] = changes;
		}
		return out;
	}

	const body = $derived.by((): SignInChanges => {
		const b: SignInChanges = {};
		if (loginType !== saved.login.type) b.login = { type: loginType };
		if (loginType === 'ldap') {
			const l = ldapChanges();
			if (Object.keys(l).length) b.ldap = l;
		}
		if (loginType === 'oauth') {
			const o: NonNullable<SignInChanges['oauth']> = {};
			if (redirectHost !== saved.oauth.redirect_host) o.redirect_host = redirectHost;
			const p = providerChanges();
			if (Object.keys(p).length) o.providers = p;
			if (Object.keys(o).length) b.oauth = o;
			if (groupAdmins !== saved.security.oauth_group_admin_management) b.security = { oauth_group_admin_management: groupAdmins };
		}
		return b;
	});
	const changed = $derived(Object.keys(body).length > 0);

	function available(t: LoginType) {
		if (t === 'ldap') return saved.login.ldap_available || saved.login.type === 'ldap';
		if (t === 'oauth') return saved.login.oauth_available || saved.login.type === 'oauth';
		return true;
	}

	async function save() {
		if (!changed) return;
		const result = await task.run(() => signInConfig.update(body), 'Sign-in settings saved.');
		if (result) {
			reset(result.config);
			onsaved(result);
		}
	}
</script>

<Section title="Sign-in" description="How readers sign in: CWA accounts, an LDAP directory or OAuth providers">
	{#snippet actions()}
		{#if changed}
			<button class="btn-ghost" disabled={task.busy} onclick={() => reset(saved)}>Discard</button>
		{/if}
		<button class="btn-primary" disabled={!changed || task.busy} onclick={save}>
			{task.busy ? 'Saving…' : changed ? 'Save sign-in' : 'Saved'}
		</button>
	{/snippet}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done && !changed}<Notice kind="success">{task.done}</Notice>{/if}

	<fieldset class="mb-5">
		<legend class="eyebrow mb-2">Login type<WikiHelp label="Login type" /></legend>
		<div class="grid grid-cols-1 gap-2 sm:grid-cols-3" role="radiogroup">
			{#each TYPES as t (t.value)}
				{@const ok = available(t.value)}
				<label
					class="flex cursor-pointer flex-col rounded-md border px-3 py-2.5 transition-colors has-[:checked]:border-accent has-[:checked]:bg-surface-2 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus {ok
						? 'border-line hover:border-accent/60'
						: 'cursor-not-allowed border-line opacity-55'}"
				>
					<span class="flex items-center gap-2 text-sm font-medium">
						<input type="radio" class="accent-[var(--color-accent)]" name="login-type" value={t.value} bind:group={loginType} disabled={!ok} />
						{t.label}
						{#if saved.login.type === t.value}<span class="chip ml-auto border-accent text-[0.65rem] text-accent">current</span>{/if}
					</span>
					<span class="mt-1 text-xs text-subtle">{ok ? t.hint : 'Support not installed on this server'}</span>
				</label>
			{/each}
		</div>
		{#if loginType !== saved.login.type}
			<p class="mt-2 text-xs text-muted">CWA restarts after the login type changes. Keep this admin's password at hand.</p>
			{#if loginType === 'oauth' && needsHttps(true, window.location)}
				<Notice kind="error">With OAuth on, everyone has to sign in over HTTPS, also with a password. You have CWA open over plain HTTP: check that its https:// address works before you save, or you lock yourself out.</Notice>
			{/if}
		{/if}
	</fieldset>

	{#if loginType === 'ldap'}
		<div class="border-t border-line pt-4">
			<h3 class="mb-1 font-serif text-lg">LDAP server</h3>
			<p class="mb-3 text-xs text-subtle">Server, port, base DN and user object filter are required. Filters need exactly one <code>%s</code>.</p>
			<div class="mb-3 grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
				<label class="text-sm">Encryption<WikiHelp label="Encryption" />
					<select class="input mt-1" bind:value={ldapEncryption}>
						{#each LDAP_ENCRYPTION as l, i (l)}<option value={i}>{l}</option>{/each}
					</select>
				</label>
				<label class="text-sm">Authentication<WikiHelp label="Authentication" />
					<select class="input mt-1" bind:value={ldapAuth}>
						{#each LDAP_AUTH as l, i (l)}<option value={i}>{l}</option>{/each}
					</select>
				</label>
			</div>
			<FieldGrid bind:values={ldap} labels={LDAP_LABELS} />
			<div class="mt-3 flex flex-wrap items-center gap-2">
				<span class="eyebrow mr-1">Browse the server</span>
				{#each LDAP_PATHS as f (f.key)}
					<button type="button" class="btn-ghost text-xs" onclick={() => (ldapPicker = { open: true, key: f.key, label: f.label })}>{f.label}…</button>
				{/each}
			</div>
			<PathPicker
				bind:open={ldapPicker.open}
				title={`Choose: LDAP ${inSentence(ldapPicker.label)}`}
				start={String(ldap[ldapPicker.key] ?? '')}
				onpick={(path) => (ldap[ldapPicker.key] = path)}
			/>
			<div class="mt-4 border-t border-line pt-3">
				<TestButton
					label="Test LDAP connection"
					run={() => adminHelpers.testLdap()}
					disabled={saved.login.type !== 'ldap' || changed}
					hint={saved.login.type !== 'ldap'
						? 'Save LDAP as the login type first'
						: changed
							? 'Save your changes first; the test uses the saved settings'
							: 'Binds with the saved service account and searches for users'}
				/>
			</div>
		</div>
	{:else if loginType === 'oauth'}
		<div class="border-t border-line pt-4">
			<label class="mb-4 block text-sm">
				<span>Redirect host<WikiHelp label="Redirect host" /></span>
				<span class="block text-xs text-subtle">Public URL CWA is reached at, if the callback URL should differ from the request host</span>
				<input class="input mt-1" bind:value={redirectHost} placeholder="https://books.example.org" />
			</label>
			<div class="grid gap-4">
				{#each providersOf(saved) as p (p.id)}
					{@const e = providers[p.provider]}
					{#if e}
						<article class="rounded-md border border-line bg-surface-2 p-4 {p.active ? 'border-l-4 border-l-accent' : ''}">
							<header class="mb-3 flex flex-wrap items-center justify-between gap-2">
								<h3 class="font-serif text-lg">{PROVIDER_NAMES[p.provider] ?? p.provider}</h3>
								<span class="chip text-xs {p.active ? 'border-accent text-accent' : 'text-subtle'}">
									{p.active ? 'Active' : 'Inactive'}
								</span>
							</header>
							<div class="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
								<label class="text-sm">Client ID<WikiHelp label="Client ID" />
									<input class="input mt-1" autocomplete="off" bind:value={e.client_id} />
								</label>
								<label class="text-sm">Client secret<WikiHelp label="Client secret" />
									<input class="input mt-1" type="password" autocomplete="new-password" bind:value={e.client_secret}
										placeholder={p.client_secret_set ? 'Stored; type to replace' : 'Not set'} />
								</label>
								{#if p.provider === 'generic'}
									{#each GENERIC_FIELDS as f (f.key)}
										<label class="text-sm">{f.label}<WikiHelp label={f.label} />
											{#if f.hint}<span class="block text-xs text-subtle">{f.hint}</span>{/if}
											<input class="input mt-1" autocomplete="off" bind:value={e[f.key]} />
										</label>
									{/each}
								{/if}
							</div>
							{#if p.provider === 'generic'}
								<div class="mt-3">
									<Toggle bind:checked={groupAdmins} label="Let the admin group decide who is an administrator" hint="Checked at every sign-in: members of the admin group above become administrators, and people who left it stop being one. Off: you choose administrators under Users." />
								</div>
								<div class="mt-3 grid grid-cols-1 gap-3 border-t border-line pt-3 sm:grid-cols-2">
									<TestButton
										label="Test metadata URL"
										run={() => adminHelpers.testMetadata(e.metadata_url)}
										disabled={!e.metadata_url?.trim()}
										hint={e.metadata_url?.trim() ? '' : 'Enter a metadata URL'}
									/>
									<TestButton
										label="Test server discovery"
										run={() => adminHelpers.testOidc(e.server_url)}
										disabled={!e.server_url?.trim()}
										hint={e.server_url?.trim() ? '' : 'Enter a server URL'}
									/>
								</div>
							{/if}
							<p class="mt-3 text-xs text-subtle">A provider is active once it has both a client ID and a secret; clear the client ID to turn it off.</p>
						</article>
					{/if}
				{:else}
					<p class="text-sm text-muted">No OAuth providers are set up on this server.</p>
				{/each}
			</div>
		</div>
	{:else}
		<p class="text-sm text-muted">Readers sign in with the username and password stored in CWA.</p>
	{/if}
</Section>
