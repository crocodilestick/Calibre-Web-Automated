<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import ErrorState from '$lib/components/ErrorState.svelte';
	import { mayReload, serverAnswers, whenServerIsBack } from '$lib/reconnect';

	// SvelteKit gives anything that is not an ApiError a 500 and a generic message;
	// hooks.client.ts marks the ones where the server never answered.
	const generic = $derived(!page.error?.message || ['Internal Error', 'Not Found'].includes(page.error.message));
	const offline = $derived(
		page.error?.code === 'unreachable' || (page.status === 500 && generic && typeof navigator !== 'undefined' && !navigator.onLine)
	);
	const status = $derived(offline ? 0 : page.status);
	const message = $derived(generic ? undefined : page.error?.message);
	const loginHref = $derived(`${base}/login?next=${encodeURIComponent(page.url.pathname + page.url.search)}`);

	// A lost connection usually comes back by itself, as when a phone leaves the Wi-Fi: open
	// the page again as soon as the server answers.
	$effect(() => {
		if (offline) return whenServerIsBack(() => location.reload(), async () => (await serverAnswers()) && mayReload());
	});
	const titles: Record<number, string> = { 0: 'Offline', 401: 'Log in', 403: 'Forbidden', 404: 'Not found' };
</script>

<svelte:head><title>{titles[status] ?? `Error ${page.status}`} · CWA</title></svelte:head>

<main class="flex min-h-dvh flex-col justify-center px-4">
	<p class="eyebrow text-center">{status === 0 ? 'No connection' : `Error ${page.status}`}</p>
	<ErrorState {status} {message} />
	{#if offline}<p class="-mt-16 mb-16 text-center text-sm text-muted" role="status">Reconnecting…</p>{/if}
	<div class="-mt-12 flex flex-wrap justify-center gap-2 pb-16">
		{#if status === 401}
			<a class="btn-primary" href={loginHref}>Log in</a>
		{:else if status === 0 || status >= 500}
			<button class="btn-primary" onclick={() => location.reload()}>Try again</button>
		{/if}
		<a class="btn-outline" href="{base}/">Back to the library</a>
	</div>
</main>
