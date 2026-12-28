<script lang="ts">
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, auth } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import AuthShell from './AuthShell.svelte';
	import OAuthButton from './OAuthButton.svelte';
	import { reopen } from '$lib/home';
	import { needsHttps } from '$lib/oauth';

	let { data } = $props();

	let username = $state('');
	let password = $state('');
	let remember = $state(true);
	let busy = $state(false);
	let error = $state('');

	const standard = $derived(data.config?.standard_login ?? true);
	const providers = $derived(data.config?.oauth_providers ?? []);
	const insecure = $derived(needsHttps(data.config?.https_only, window.location));
	const ldap = $derived(data.config?.login_type === 'ldap');

	// Server messages are already readable; these add what to do next.
	function describe(e: unknown): string {
		if (!(e instanceof ApiError)) return 'Could not reach the server. Check your connection and try again.';
		switch (e.code) {
			case 'invalid_credentials':
				return ldap ? 'Wrong username or password for your directory account.' : 'Wrong username or password.';
			case 'rate_limited':
				return 'Too many attempts. Wait a minute before trying again.';
			case 'no_local_account':
				return 'Your directory login worked, but there is no library account for it. Ask an administrator.';
			case 'standard_login_disabled':
				return 'Username and password login is turned off on this server.';
			default:
				return e.message || `Login failed (${e.status}).`;
		}
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		error = '';
		busy = true;
		try {
			await auth.login(username, password, remember);
			if (data.next === `${base}/`) reopen();
			await goto(data.next, { invalidateAll: true, replaceState: true });
		} catch (e) {
			error = describe(e);
			password = '';
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>Log in · CWA</title></svelte:head>

<AuthShell>
	{#snippet heading()}Welcome back<br />to <span class="text-accent italic">the stacks.</span>{/snippet}
	{#if !data.config}
		<p class="mb-4 flex items-start gap-2 rounded-xl bg-surface-2 px-3 py-2.5 text-sm text-muted" role="status">
			<Icon name="alert" size={16} class="mt-0.5 shrink-0" />Couldn't load the login options from the server; trying a standard login.
		</p>
	{/if}
	{#if data.leaving}
		<p class="text-sm text-muted" role="status">Taking you to your sign-in provider…</p>
	{:else if insecure}
		<p class="flex items-start gap-2 rounded-xl bg-surface-2 px-3 py-2.5 text-sm text-muted" role="status">
			<Icon name="lock" size={16} class="mt-0.5 shrink-0" />
			This library only lets people sign in over HTTPS, and this address isn’t secure. Open CWA at its https:// address{data.config?.https_url ? '' : ', or ask whoever runs it for that address'}.
		</p>
		{#if data.config?.https_url}
			<a class="btn-primary mt-4 min-h-12 w-full text-base" href="{data.config.https_url}{base}/login?next={encodeURIComponent(data.next)}" rel="external">
				Go to {new URL(data.config.https_url).host}
			</a>
		{/if}
	{:else}
		{#each data.notices as notice, i (i)}
			<p
				class="mb-4 flex items-start gap-2 rounded-xl px-3 py-2.5 text-sm {notice.kind === 'error'
					? 'bg-danger/10 text-danger'
					: 'bg-surface-2 text-muted'}"
				role={notice.kind === 'error' ? 'alert' : 'status'}
			>
				<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{notice.message}
			</p>
		{/each}
		{#if standard}
			<form class="flex flex-col gap-4" onsubmit={submit}>
				<label class="flex flex-col gap-2 text-sm">
					<span>{ldap ? 'Directory username' : 'Username'}</span>
					<!-- svelte-ignore a11y_autofocus -->
					<input
						class="input min-h-12 bg-bg text-base"
						name="username"
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						required
						autofocus
						bind:value={username}
					/>
				</label>
				<label class="flex flex-col gap-2 text-sm">
					<span>Password</span>
					<input
						class="input min-h-12 bg-bg text-base"
						type="password"
						name="password"
						autocomplete="current-password"
						required
						bind:value={password}
					/>
				</label>
				<label class="flex items-center gap-2.5 text-sm text-muted">
					<input type="checkbox" class="size-4 accent-accent" bind:checked={remember} />
					Keep me signed in
				</label>

				{#if error}
					<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
						<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}
					</p>
				{/if}

				<button class="btn-primary mt-1 min-h-12 text-base" type="submit" disabled={busy}>
					{busy ? 'Opening…' : 'Open the library'}
				</button>
			</form>
		{:else if !providers.length}
			<p class="text-sm text-muted">Standard login is disabled on this server.</p>
		{/if}

		{#if providers.length}
			<div class="flex flex-col gap-2.5 {standard ? 'mt-6' : ''}">
				{#if standard}
					<div class="mb-1 flex items-center gap-3" aria-hidden="true">
						<span class="h-px flex-1 bg-line"></span><span class="eyebrow">or</span><span class="h-px flex-1 bg-line"></span>
					</div>
				{/if}
				{#each providers as provider (provider.id)}
					<OAuthButton {provider} next={data.next} />
				{/each}
			</div>
		{/if}

		{#if data.config && (data.config.remote_login || data.config.registration || (standard && data.config.password_reset))}
			<div class="mt-6 flex flex-wrap justify-center gap-x-5 gap-y-2 border-t border-line pt-5 text-sm">
				{#if data.config.remote_login}
					<a class="text-accent hover:underline" href="{base}/remote">Log in with another device</a>
				{/if}
				{#if data.config.registration}
					<a class="text-accent hover:underline" href="{base}/register">Create an account</a>
				{/if}
				{#if standard && data.config.password_reset && !ldap}
					<a class="text-subtle hover:text-fg" href="{base}/forgot{username ? `?username=${encodeURIComponent(username)}` : ''}">Forgot password?</a>
				{/if}
			</div>
		{/if}
	{/if}

	{#snippet footer()}
		{#if data.config?.anonymous_browsing}
			<a class="text-accent hover:underline" href="{base}/">Browse as a guest</a>
		{:else}<span></span>{/if}
	{/snippet}
</AuthShell>
