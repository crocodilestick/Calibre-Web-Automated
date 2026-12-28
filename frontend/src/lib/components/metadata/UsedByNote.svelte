<script lang="ts">
	import type { UsedBy } from '$api';
	import { plural } from '$lib/i18n';

	// What else looks for these values. On a rename it follows; on a delete it finds nothing more.
	let { used, moves }: { used: UsedBy; moves: boolean } = $props();
</script>

{#if used.shelves || used.hidden_from || used.limited_to}
	<div class="rounded-xl bg-surface-2/70 px-3 py-2 text-xs text-muted">
		<p>{moves ? 'These follow the new name:' : 'These look for it and will find no more books by it:'}</p>
		<ul class="mt-1 list-disc pl-4">
			{#if used.shelves}<li>{plural(used.shelves, 'magic shelf or shared library', 'magic shelves and shared libraries')}</li>{/if}
			{#if used.hidden_from}<li>{plural(used.hidden_from, 'account that must not see books with it', 'accounts that must not see books with it')}</li>{/if}
			{#if used.limited_to}<li>{plural(used.limited_to, 'account that sees only books with it', 'accounts that see only books with it')}</li>{/if}
		</ul>
		{#if !moves && used.hidden_from}<p class="mt-1 font-medium text-danger">Books hidden by it become visible to them.</p>{/if}
	</div>
{/if}
