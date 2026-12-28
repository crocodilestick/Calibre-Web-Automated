<script lang="ts">
	import { base } from '$app/paths';
	import { ApiError, auth, type AuthConfig, type AuthConfigRegistration } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import AuthShell from '../login/AuthShell.svelte';

	let { data } = $props();

	let name = $state('');
	let email = $state('');
	let busy = $state(false);
	let error = $state('');
	let done = $state('');

	const enabled = $derived(data.config?.registration ?? false);
	const emailIsName = $derived(
		(data.config as (AuthConfig & AuthConfigRegistration) | null)?.registration_email_as_username ?? false
	);
	const mailReady = $derived(data.config?.password_reset ?? false);

	function describe(e: unknown): string {
		if (!(e instanceof ApiError)) return 'Could not reach the server. Check your connection and try again.';
		switch (e.code) {
			case 'rate_limited':
				return 'Too many sign-ups from here. Wait a minute before trying again.';
			case 'email_not_allowed':
				return 'Accounts with this email address are not allowed on this server.';
			case 'mail_not_configured':
				return 'The server cannot send email yet, so it cannot send your password. Ask an administrator.';
			case 'registration_disabled':
				return 'Registration is turned off on this server.';
			default:
				return e.message || `Registration failed (${e.status}).`;
		}
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		error = '';
		busy = true;
		try {
			await auth.register({ name: emailIsName ? undefined : name.trim(), email: email.trim() });
			done = email.trim();
		} catch (e) {
			error = describe(e);
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>Create an account · CWA</title></svelte:head>

<AuthShell>
	{#snippet heading()}Pull up<br />a <span class="text-accent italic">chair.</span>{/snippet}

	{#if done}
		<div class="flex flex-col gap-4" role="status">
			<span class="grid size-11 place-items-center rounded-full bg-accent/15 text-accent">
				<Icon name="check" size={20} />
			</span>
			<h2 class="font-serif text-3xl">Check your inbox</h2>
			<p class="text-sm text-muted">
				Your account is ready. We sent a password to <strong class="break-all text-fg">{done}</strong>. Use it to log in, then
				change it in your settings.
			</p>
			<a class="btn-primary min-h-12 text-base" href="{base}/login">Go to login</a>
		</div>
	{:else if !data.config}
		<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
			<Icon name="alert" size={16} class="mt-0.5 shrink-0" />Couldn't reach the server. Reload to try again.
		</p>
	{:else if !enabled}
		<div class="flex flex-col gap-3">
			<h2 class="font-serif text-3xl">Invitation only</h2>
			<p class="text-sm text-muted">This library does not take sign-ups. Ask an administrator for an account.</p>
		</div>
	{:else}
		<form class="flex flex-col gap-4" onsubmit={submit}>
			<h2 class="font-serif text-3xl">Create an account</h2>
			<p class="-mt-2 text-sm text-muted">We'll email you a password to get started.</p>
			{#if !mailReady}
				<p class="flex items-start gap-2 rounded-xl bg-surface-2 px-3 py-2.5 text-sm text-muted" role="status">
					<Icon name="alert" size={16} class="mt-0.5 shrink-0" />The server's email isn't set up, so sign-up may fail. Ask an
					administrator.
				</p>
			{/if}
			{#if !emailIsName}
			<label class="flex flex-col gap-2 text-sm">
				<span>Username</span>
				<!-- svelte-ignore a11y_autofocus -->
				<input
					class="input min-h-12 bg-bg text-base"
					name="name"
					autocomplete="username"
					autocapitalize="none"
					spellcheck="false"
					required
					autofocus
					bind:value={name}
				/>
			</label>
			{/if}
			<label class="flex flex-col gap-2 text-sm">
				<span>{emailIsName ? 'Email (also your username)' : 'Email'}</span>
				<input
					class="input min-h-12 bg-bg text-base"
					type="email"
					name="email"
					autocomplete="email"
					required
					bind:value={email}
				/>
			</label>

			{#if error}
				<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
					<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}
				</p>
			{/if}

			<button class="btn-primary mt-1 min-h-12 text-base" type="submit" disabled={busy}>
				{busy ? 'Signing you up…' : 'Create account'}
			</button>
		</form>
	{/if}

	{#snippet footer()}
		<a class="text-accent hover:underline" href="{base}/login">Back to login</a>
	{/snippet}
</AuthShell>
