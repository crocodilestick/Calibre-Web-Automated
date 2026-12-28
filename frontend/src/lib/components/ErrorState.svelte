<script lang="ts">
	import { ApiError } from '$api';
	import Icon from './Icon.svelte';

	/**
	 * Pass title/message directly, or an `error` (ApiError, network TypeError, anything)
	 * and/or a `status` to get a sensible title and message for it. `retry` adds a
	 * "Try again" button.
	 */
	let {
		title,
		message,
		status,
		error,
		retry
	}: {
		title?: string;
		message?: string;
		status?: number;
		error?: unknown;
		retry?: () => void;
	} = $props();

	const COPY: Record<number, [string, string]> = {
		0: ["Can't reach the library", 'The server did not answer. Check your connection and try again.'],
		401: ['Please log in', 'Your session has ended. Log in again to continue.'],
		403: ['Off limits', "Your account isn't allowed to open this."],
		404: ['Not on the shelf', "We couldn't find what you were looking for."],
		429: ['Slow down a moment', 'Too many requests. Wait a minute and try again.'],
		500: ['Something went wrong', 'The server hit an error. Try again in a moment.'],
		503: ['Temporarily unavailable', 'The server is busy or a service it needs is down. Try again shortly.']
	};

	const code = $derived(
		status ??
			(error instanceof ApiError ? error.status : error instanceof TypeError ? 0 : error ? 500 : undefined)
	);
	const copy = $derived(code === undefined ? undefined : (COPY[code] ?? (code >= 500 ? COPY[500] : undefined)));
	const detail = $derived(error instanceof ApiError ? error.message : '');
	const shownTitle = $derived(title ?? copy?.[0] ?? 'Something went wrong');
	const shownMessage = $derived(message || detail || copy?.[1] || '');
</script>

<div class="mx-auto flex max-w-md flex-col items-center gap-3 py-20 text-center" role="alert">
	<Icon name={code === 403 || code === 401 ? 'lock' : 'alert'} size={32} class={code === 404 ? 'text-accent' : 'text-danger'} />
	<h2 class="font-serif text-3xl">{shownTitle}</h2>
	{#if shownMessage}<p class="text-sm text-muted">{shownMessage}</p>{/if}
	{#if retry}<button class="btn-outline mt-2" onclick={retry}>Try again</button>{/if}
</div>
