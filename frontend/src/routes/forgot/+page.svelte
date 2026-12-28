<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { ApiError, auth } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import AuthShell from '../login/AuthShell.svelte';

	let { data } = $props();

	let username = $state(untrack(() => data.username));
	let busy = $state(false);
	let error = $state('');
	let sent = $state(false);

	const available = $derived(
		!!data.config && data.config.password_reset && data.config.standard_login && data.config.login_type !== 'ldap'
	);

	function describe(e: unknown): string {
		if (!(e instanceof ApiError)) return 'Could not reach the server. Check your connection and try again.';
		switch (e.code) {
			case 'invalid_username':
				return 'There is no account with that username.';
			case 'rate_limited':
				return 'Too many attempts. Wait a minute before trying again.';
			case 'mail_not_configured':
				return 'The server cannot send email yet. Ask an administrator to reset your password.';
			default:
				return e.message || `Password reset failed (${e.status}).`;
		}
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		error = '';
		busy = true;
		try {
			await auth.forgotPassword(username.trim());
			sent = true;
		} catch (e) {
			error = describe(e);
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>Forgot password · CWA</title></svelte:head>

<AuthShell>
	{#snippet heading()}Lost your<br /><span class="text-accent italic">bookmark?</span>{/snippet}

	{#if sent}
		<div class="flex flex-col gap-4" role="status">
			<span class="grid size-11 place-items-center rounded-full bg-accent/15 text-accent">
				<Icon name="check" size={20} />
			</span>
			<h2 class="font-serif text-3xl">New password sent</h2>
			<p class="text-sm text-muted">
				A new password is on its way to the email address on file for <strong class="break-all text-fg">{username}</strong>.
				Your old password no longer works.
			</p>
			<a class="btn-primary min-h-12 text-base" href="{base}/login">Back to login</a>
		</div>
	{:else if !data.config}
		<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
			<Icon name="alert" size={16} class="mt-0.5 shrink-0" />Couldn't reach the server. Reload to try again.
		</p>
	{:else if !available}
		<div class="flex flex-col gap-3">
			<h2 class="font-serif text-3xl">Ask an administrator</h2>
			<p class="text-sm text-muted">
				{data.config.login_type === 'ldap'
					? 'Passwords are managed by your directory, not by this library.'
					: "This server can't reset passwords by email. An administrator can set a new one for you."}
			</p>
		</div>
	{:else}
		<form class="flex flex-col gap-4" onsubmit={submit}>
			<h2 class="font-serif text-3xl">Reset your password</h2>
			<p class="-mt-2 text-sm text-muted">We'll email a new password to the address on your account.</p>
			<label class="flex flex-col gap-2 text-sm">
				<span>Username</span>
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

			{#if error}
				<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
					<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}
				</p>
			{/if}

			<button class="btn-primary mt-1 min-h-12 text-base" type="submit" disabled={busy}>
				{busy ? 'Sending…' : 'Email me a new password'}
			</button>
		</form>
	{/if}

	{#snippet footer()}
		<a class="text-accent hover:underline" href="{base}/login">Back to login</a>
		<span></span>
	{/snippet}
</AuthShell>
