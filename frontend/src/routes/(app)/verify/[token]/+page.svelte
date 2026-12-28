<script lang="ts">
	import { base } from '$app/paths';
	import { ApiError, auth } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';

	let { data } = $props();

	type Phase = 'confirm' | 'busy' | 'done' | 'error';
	let phase = $state<Phase>('confirm');
	let error = $state('');

	function describe(e: unknown): string {
		if (!(e instanceof ApiError)) return 'Could not reach the server. Check your connection and try again.';
		switch (e.code) {
			case 'token_not_found':
				return 'This code is not valid. Check it, or get a new one on the other device.';
			case 'token_expired':
				return 'This code has expired. Get a new one on the other device.';
			case 'token_used':
				return 'This code was already approved.';
			case 'remote_login_disabled':
				return 'Logging in with another device is turned off on this server.';
			default:
				return e.message || `Approval failed (${e.status}).`;
		}
	}

	async function approve() {
		phase = 'busy';
		error = '';
		try {
			await auth.remote.verify(data.token);
			phase = 'done';
		} catch (e) {
			error = describe(e);
			phase = 'error';
		}
	}
</script>

<svelte:head><title>Approve device · CWA</title></svelte:head>

<div class="mx-auto w-full max-w-xl">
	<PageHeader heading="Approve a *device.*" subtitle="Someone is logging in with your account on another screen." />

	<div class="rounded-2xl border border-line bg-surface p-6 sm:p-8">
		<div class="mb-6 rounded-xl border border-line bg-bg px-4 py-5 text-center">
			<span class="eyebrow">Code</span>
			<p class="mt-1 font-mono text-4xl tracking-[0.25em] break-all text-accent sm:text-5xl">{data.token}</p>
		</div>

		{#if phase === 'done'}
			<div class="flex flex-col gap-4" role="status">
				<p class="flex items-center gap-2 text-accent"><Icon name="check" size={18} />Approved. Return to your other device.</p>
				<a class="btn-outline min-h-11 self-start" href="{base}/">Back to the library</a>
			</div>
		{:else}
			<p class="mb-4 text-sm text-muted">
				Only approve if this code matches the one on the device you're logging in to. It will be signed in as
				<strong class="text-fg">{data.user.name}</strong>.
			</p>
			{#if phase === 'error'}
				<p class="mb-4 flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
					<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}
				</p>
			{/if}
			<div class="flex flex-wrap gap-2">
				<button class="btn-primary min-h-11" onclick={approve} disabled={phase === 'busy'}>
					{phase === 'busy' ? 'Approving…' : 'Approve login'}
				</button>
				<a class="btn-ghost min-h-11" href="{base}/">Cancel</a>
			</div>
		{/if}
	</div>
</div>
