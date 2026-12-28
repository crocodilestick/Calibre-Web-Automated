<script lang="ts">
	// Below lg the top bar has no room for the library's name, so say here which books are shown.
	import { libraryLabel, switchLibrary } from '$lib/state/library';
	import { session } from '$lib/state/session.svelte';

	const home = $derived(session.user?.default_library ?? null);
	const away = $derived(!!session.menuLibraries.length && session.libraryId !== home);
</script>

{#if away}
	<p class="flex items-center gap-3 border-b border-line px-4 pb-2 text-sm text-muted sm:px-6 lg:hidden">
		<span class="min-w-0 truncate">Showing <span class="text-fg">{session.library ? libraryLabel(session.library) : session.everyBook}</span></span>
		<button type="button" class="ml-auto shrink-0 text-accent hover:underline" onclick={() => switchLibrary(null)}>
			{home === null ? `Show ${session.everyBook}` : 'Back to my library'}
		</button>
	</p>
{/if}
