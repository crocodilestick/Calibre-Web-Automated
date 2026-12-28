<script lang="ts">
	// Tells admins about a new CWA release (Settings > Updates > "Check for new versions every day").
	// Hiding it hides that release; the next one shows again.
	import { base } from '$app/paths';
	import { admin } from '$lib/api/admin';
	import Icon from '$lib/components/Icon.svelte';
	import { session } from '$lib/state/session.svelte';

	const KEY = 'cwa:update-note';
	let version = $state('');
	const wanted = $derived(!!session.user?.features?.update_notices);
	$effect(() => {
		if (!wanted) return;
		admin.update.notice().then(
			(update) => {
				const latest = update.update_available ? (update.latest_version ?? '') : '';
				version = localStorage.getItem(KEY) === latest ? '' : latest;
			},
			() => {} // no answer is no news
		);
	});
	function hide() {
		localStorage.setItem(KEY, version);
		version = '';
	}
</script>

{#if wanted && version}
	<aside class="mb-6 flex items-center gap-3 rounded-lg border border-line px-4 py-2.5 text-sm text-muted">
		<Icon name="download" size={16} class="shrink-0 text-accent" />
		<p class="min-w-0 flex-1">CWA {version} is out. <a class="text-accent hover:underline" href="{base}/admin/updates">What’s new and how to update</a></p>
		<button class="btn-ghost shrink-0" onclick={hide} aria-label="Hide"><Icon name="x" size={16} /></button>
	</aside>
{/if}
