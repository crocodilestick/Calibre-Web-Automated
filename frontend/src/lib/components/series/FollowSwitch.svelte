<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { ApiError, seriesNews } from '$api';

	let { seriesId, on }: { seriesId: number | string; on: boolean } = $props();
	let error = $state('');

	async function set(box: HTMLInputElement) {
		error = '';
		try {
			await seriesNews.follow(seriesId, box.checked);
		} catch (e) {
			box.checked = on;
			error = e instanceof ApiError ? e.message : 'Could not reach the server.';
		}
		await invalidate('app:series-news');
	}
</script>

<label class="flex min-h-11 cursor-pointer items-center gap-3 text-sm" title="On the Upcoming page, and as a message if you linked Telegram or ntfy">
	<input type="checkbox" role="switch" class="peer sr-only" checked={on} onchange={(e) => set(e.currentTarget)} />
	Tell me about new books
	<span
		aria-hidden="true"
		class="relative h-5 w-9 shrink-0 rounded-full bg-surface-3 transition-colors peer-checked:bg-accent peer-focus-visible:outline-2 peer-focus-visible:outline-focus after:absolute after:top-0.5 after:left-0.5 after:size-4 after:rounded-full after:bg-fg after:transition-transform peer-checked:after:translate-x-4 peer-checked:after:bg-accent-fg"
	></span>
</label>
{#if error}<span class="text-sm text-danger" role="alert">{error}</span>{/if}
