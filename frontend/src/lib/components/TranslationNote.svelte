<script lang="ts">
	// People reading CWA in another language can correct it on Weblate. Shown until hidden, or
	// until an admin turns "Translation help notices" off (View defaults).
	import Icon from '$lib/components/Icon.svelte';
	import { locale, WEBLATE } from '$lib/i18n';
	import { session } from '$lib/state/session.svelte';

	const key = `cwa:translation-note:${locale}`;
	let hidden = $state(true);
	$effect(() => {
		hidden = locale === 'en' || localStorage.getItem(key) === '1';
	});
	function hide() {
		localStorage.setItem(key, '1');
		hidden = true;
	}
</script>

{#if !hidden && session.user?.features?.translation_notices}
	<aside class="mb-6 flex items-center gap-3 rounded-lg border border-line px-4 py-2.5 text-sm text-muted">
		<Icon name="globe" size={16} class="shrink-0 text-accent" />
		<p class="min-w-0 flex-1">Parts of this translation were made by a machine. If something reads wrong, you can <a class="text-accent hover:underline" href={WEBLATE} target="_blank" rel="noopener noreferrer">correct it on Weblate</a>, no coding needed.</p>
		<button class="btn-ghost shrink-0" onclick={hide} aria-label="Hide"><Icon name="x" size={16} /></button>
	</aside>
{/if}
