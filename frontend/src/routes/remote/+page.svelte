<script lang="ts">
	import { copyText } from '$lib/clipboard';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, auth, type RemoteLoginStart } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import QrCode from '$lib/components/QrCode.svelte';
	import AuthShell from '../login/AuthShell.svelte';

	let { data } = $props();

	type Phase = 'starting' | 'waiting' | 'expired' | 'verified' | 'error';
	let phase = $state<Phase>('starting');
	let ticket = $state<RemoteLoginStart | null>(null);
	let error = $state('');
	let copied = $state(false);
	let now = $state(Date.now());

	const enabled = $derived(data.config?.remote_login ?? false);
	const secondsLeft = $derived(
		ticket ? Math.max(0, Math.round((new Date(ticket.expires_at).getTime() - now) / 1000)) : 0
	);
	const clock = $derived(`${Math.floor(secondsLeft / 60)}:${String(secondsLeft % 60).padStart(2, '0')}`);

	async function start() {
		phase = 'starting';
		error = '';
		ticket = null;
		try {
			ticket = await auth.remote.start();
			now = Date.now();
			phase = 'waiting';
		} catch (e) {
			phase = 'error';
			error =
				e instanceof ApiError
					? e.code === 'remote_login_disabled'
						? 'Logging in with another device is turned off on this server.'
						: e.message
					: 'Could not reach the server. Check your connection and try again.';
		}
	}

	$effect(() => {
		if (enabled) untrack(start);
	});

	// Poll while waiting; stop as soon as the phase changes or the page is left.
	$effect(() => {
		if (phase !== 'waiting' || !ticket) return;
		const token = ticket.token;
		const controller = new AbortController();
		let inFlight = false;
		const tick = setInterval(() => (now = Date.now()), 1000);
		const poll = setInterval(async () => {
			if (inFlight) return;
			inFlight = true;
			try {
				const result = await auth.remote.status(token, { signal: controller.signal });
				if (result.status === 'verified') {
					phase = 'verified';
					await goto(data.next, { invalidateAll: true, replaceState: true });
				} else if (result.status === 'expired') {
					phase = 'expired';
				}
			} catch (e) {
				if (controller.signal.aborted) return;
				if (e instanceof ApiError && e.status === 404) phase = 'expired';
				// Network blips: keep polling.
			} finally {
				inFlight = false;
			}
		}, 3000);
		return () => {
			clearInterval(tick);
			clearInterval(poll);
			controller.abort();
		};
	});

	$effect(() => {
		if (phase === 'waiting' && ticket && secondsLeft === 0) phase = 'expired';
	});

	async function copy() {
		if (!ticket) return;
		try {
			await copyText(ticket.verify_url);
			copied = true;
			setTimeout(() => (copied = false), 2000);
		} catch {
			copied = false;
		}
	}
</script>

<svelte:head><title>Log in with another device · CWA</title></svelte:head>

<AuthShell>
	{#snippet heading()}Borrow a<br /><span class="text-accent italic">library card.</span>{/snippet}

	{#if !data.config}
		<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
			<Icon name="alert" size={16} class="mt-0.5 shrink-0" />Couldn't reach the server. Reload to try again.
		</p>
	{:else if !enabled}
		<div class="flex flex-col gap-3">
			<h2 class="font-serif text-3xl">Not available</h2>
			<p class="text-sm text-muted">Logging in with another device is turned off on this server.</p>
		</div>
	{:else if phase === 'starting'}
		<p class="flex items-center gap-2 text-sm text-muted" role="status">
			<span class="size-4 animate-spin rounded-full border-2 border-line border-t-accent"></span>Getting a code…
		</p>
	{:else if phase === 'error'}
		<div class="flex flex-col gap-4">
			<p class="flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
				<Icon name="alert" size={16} class="mt-0.5 shrink-0" />{error}
			</p>
			<button class="btn-outline min-h-11" onclick={start}>Try again</button>
		</div>
	{:else if ticket}
		<div class="flex flex-col gap-4">
			<h2 class="font-serif text-3xl">Approve from a logged-in device</h2>
			<p class="-mt-2 text-sm text-muted">
				On a phone or computer where you're already logged in, scan the code or open this link and confirm.
			</p>

			{#if phase === 'waiting'}
				<div class="flex justify-center rounded-xl border border-line bg-bg p-3">
					<QrCode
						value={ticket.verify_url}
						size={176}
						label="QR code linking to the approval page for code {ticket.token}"
					/>
				</div>
			{/if}

			<div class="rounded-xl border border-line bg-bg px-4 py-5 text-center">
				<span class="eyebrow">Code</span>
				<p class="mt-1 font-mono text-4xl tracking-[0.25em] text-accent sm:text-5xl">{ticket.token}</p>
			</div>

			<div class="flex items-stretch gap-2">
				<a
					class="input flex min-h-11 min-w-0 flex-1 items-center truncate bg-bg text-sm text-muted"
					href={ticket.verify_url}
					target="_blank"
					rel="noopener">{ticket.verify_url}</a
				>
				<button class="btn-outline min-h-11 shrink-0" onclick={copy} aria-label="Copy link">
					<Icon name={copied ? 'check' : 'file'} size={16} />{copied ? 'Copied' : 'Copy'}
				</button>
			</div>

			{#if phase === 'waiting'}
				<p class="flex items-center gap-2 text-sm text-muted" role="status" aria-live="polite">
					<span class="size-3 animate-pulse rounded-full bg-accent"></span>
					Waiting for approval · expires in {clock}
				</p>
			{:else if phase === 'verified'}
				<p class="flex items-center gap-2 text-sm text-accent" role="status">
					<Icon name="check" size={16} />Approved. Opening the library…
				</p>
			{:else if phase === 'expired'}
				<div class="flex flex-col gap-3">
					<p class="flex items-start gap-2 rounded-xl bg-surface-2 px-3 py-2.5 text-sm text-muted" role="status">
						<Icon name="alert" size={16} class="mt-0.5 shrink-0" />This code has expired.
					</p>
					<button class="btn-primary min-h-11" onclick={start}>Get a new code</button>
				</div>
			{/if}
		</div>
	{/if}

	{#snippet footer()}
		<a class="text-accent hover:underline" href="{base}/login">Back to login</a>
		<span></span>
	{/snippet}
</AuthShell>
