<script lang="ts">
	import { base } from '$app/paths';
	import { ApiError, koreader } from '$api';
	import type { PendingPairing } from '$lib/api/koreader';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';

	let { data } = $props();

	type Phase = 'enter' | 'checking' | 'confirm' | 'busy' | 'done' | 'refused' | 'error';
	// svelte-ignore state_referenced_locally
	let code = $state(data.code);
	let phase = $state<Phase>('enter');
	let pending = $state<PendingPairing | null>(null);
	let name = $state('');
	let error = $state('');

	function describe(e: unknown): string {
		if (!(e instanceof ApiError)) return 'Could not reach the server. Check your connection and try again.';
		switch (e.code) {
			case 'not_found':
				return 'No device is waiting with that code. Codes last 10 minutes: start pairing again on the device.';
			case 'too_many_attempts':
				return 'Too many wrong codes. Wait a few minutes, then try again.';
			case 'koreader_sync_disabled':
				return 'KOReader sync is turned off on this server. An admin can turn it on in Settings.';
			default:
				return e.message || `Pairing failed (${e.status}).`;
		}
	}

	async function check() {
		if (!code.trim()) return;
		phase = 'checking';
		error = '';
		try {
			pending = await koreader.pairing(code.trim());
			name = pending.device;
			phase = 'confirm';
		} catch (e) {
			error = describe(e);
			phase = 'error';
		}
	}

	async function approve() {
		if (!pending) return;
		phase = 'busy';
		error = '';
		try {
			await koreader.approvePairing(pending.code, name.trim() || undefined);
			phase = 'done';
		} catch (e) {
			error = describe(e);
			phase = 'error';
		}
	}

	async function refuse() {
		if (!pending) return;
		try {
			await koreader.refusePairing(pending.code);
		} catch {
			// Unanswered pairings expire on their own.
		}
		phase = 'refused';
	}

	$effect(() => {
		if (data.code) void check();
	});
</script>

<svelte:head><title>Pair a reading device · CWA</title></svelte:head>

<div class="mx-auto w-full max-w-xl">
	<PageHeader heading="Pair a *reading device.*" subtitle="KOReader on your e-reader shows a code. Approve it here and the device signs in with its own sync password." />

	<div class="rounded-2xl border border-line bg-surface p-6 sm:p-8">
		{#if phase === 'done'}
			<div class="flex flex-col gap-4" role="status">
				<p class="flex items-center gap-2 text-accent"><Icon name="check" size={18} />Paired. The device finishes setting up by itself within a few seconds.</p>
				<p class="text-sm text-muted">You can rename or revoke it later in Settings, under KOReader.</p>
				<div class="flex flex-wrap gap-2">
					<a class="btn-outline min-h-11" href="{base}/settings/koreader/devices">KOReader settings</a>
					<a class="btn-ghost min-h-11" href="{base}/">Back to the library</a>
				</div>
			</div>
		{:else if phase === 'refused'}
			<p class="mb-4 text-sm text-muted" role="status">Refused. The device was not given access.</p>
			<a class="btn-outline min-h-11" href="{base}/">Back to the library</a>
		{:else if (phase === 'confirm' || phase === 'busy') && pending}
			<div class="mb-6 rounded-xl border border-line bg-bg px-4 py-5 text-center">
				<span class="eyebrow">Code</span>
				<p class="mt-1 font-mono text-4xl tracking-[0.2em] text-accent sm:text-5xl">{pending.code}</p>
			</div>
			<p class="mb-4 text-sm text-muted">
				Approve only if this matches the code on your device. It will sync as
				<strong class="text-fg">{data.user.name}</strong>.
			</p>
			<label class="mb-5 flex flex-col gap-1.5 text-sm">
				<span class="text-muted">Device name</span>
				<input class="input min-h-11" bind:value={name} maxlength="60" autocomplete="off" />
			</label>
			<div class="flex flex-wrap gap-2">
				<button class="btn-primary min-h-11" onclick={approve} disabled={phase === 'busy'}>
					{phase === 'busy' ? 'Pairing…' : 'Approve device'}
				</button>
				<button class="btn-ghost min-h-11" onclick={refuse} disabled={phase === 'busy'}>Refuse</button>
			</div>
		{:else}
			<form class="flex flex-col gap-4" onsubmit={(e) => { e.preventDefault(); void check(); }}>
				<label class="flex flex-col gap-1.5 text-sm">
					<span class="text-muted">Code shown on the device</span>
					<input class="input min-h-11 font-mono text-lg tracking-[0.2em] uppercase" bind:value={code}
						placeholder="XXXX-XXXX" maxlength="12" autocomplete="off" autocapitalize="characters" spellcheck="false" />
				</label>
				{#if phase === 'error'}
					<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
						<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}
					</p>
				{/if}
				<button class="btn-primary min-h-11 self-start" type="submit" disabled={phase === 'checking' || !code.trim()}>
					{phase === 'checking' ? 'Checking…' : 'Find device'}
				</button>
			</form>
		{/if}
	</div>
</div>
