<script lang="ts">
	import { goto } from '$app/navigation';
	import { base } from '$app/paths';
	import { page as here } from '$app/state';
	import { canOpen } from '$lib/search/entries';
	import { findTarget, reveal } from '$lib/search/reveal';
	import { session } from '$lib/state/session.svelte';
	import type { WikiPage } from '$lib/wiki/compile';

	// A wiki page's text. In the panel (onwiki set) its links stay in the panel, and headings
	// carry data-section instead of an id, which the page beside it may already use.
	let { page, onwiki, onleave }: { page: WikiPage; onwiki?: (target: string) => void; onleave?: () => void } = $props();

	/** Wiki links lead to the app's own copy; "Settings → Kobo" opens that page for who may. */
	function dress(html: string): string {
		return html
			.replace(/<a href="[^"]*" data-wiki="([^"]*)"/g, (_, to) => `<a href="${base}/wiki/${to}" data-wiki="${to}"`)
			.replace(/<strong data-app="([^"]*)">([\s\S]*?)<\/strong>/g, (_, to: string, inner) =>
				canOpen(to.replace(/#.*/, ''), session.user) ? `<a class="wiki-app" href="${base}${to}" title="Open in CWA">${inner}</a>` : `<strong>${inner}</strong>`
			);
	}
	const sections = $derived(page.sections.map((s) => ({ ...s, html: dress(s.html) })));

	function onclick(event: MouseEvent) {
		if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
		const link = (event.target as HTMLElement).closest('a');
		if (!link) return;
		if (link.dataset.wiki !== undefined && onwiki) {
			event.preventDefault();
			onwiki(link.dataset.wiki);
		} else if (link.classList.contains('wiki-app')) {
			event.preventDefault();
			onleave?.();
			const to = new URL(link.href);
			const label = findTarget(to.hash);
			const shown = to.pathname === here.url.pathname ? Promise.resolve() : goto(to);
			shown.then(() => label && reveal(label));
		}
	}
</script>

<!-- The links inside are real links; this only decides where they open. -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="wiki" {onclick}>
	{#each sections as s (s.level === 1 ? '' : s.id)}
		<section id={onwiki || s.level === 1 ? undefined : s.id} data-section={s.level === 1 ? '' : s.id} class="scroll-mt-20">
			{#if s.level === 2}<h2>{s.title}</h2>{:else if s.level === 3}<h3>{s.title}</h3>{/if}
			{@html s.html}
		</section>
	{/each}
</div>
