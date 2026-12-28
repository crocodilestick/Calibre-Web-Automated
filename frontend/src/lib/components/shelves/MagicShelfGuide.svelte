<script lang="ts">
	import { browser } from '$app/environment';
	import Icon from '$lib/components/Icon.svelte';
	import MagicShelfIcon from '$lib/components/MagicShelfIcon.svelte';
	import { RECIPES, type Recipe } from './recipes';

	// The "What are magic shelves?" card under the form: how rules work, worked recipes
	// that load into the editor, and the fine print on sharing, Kobo and refreshing.
	let { onuse }: { onuse: (recipe: Recipe) => void } = $props();

	const KEY = 'cwa.magicShelfGuide.open';
	let open = $state(browser && localStorage.getItem(KEY) === '1');

	function toggle() {
		open = !open;
		if (browser) localStorage.setItem(KEY, open ? '1' : '0');
	}
</script>

<section class="overflow-hidden rounded-2xl border border-line bg-surface" aria-labelledby="ms-guide-title">
	<button
		type="button"
		class="flex w-full items-center gap-4 px-5 py-4 text-left transition-colors hover:bg-surface-2/60"
		aria-expanded={open}
		aria-controls="ms-guide-body"
		onclick={toggle}
	>
		<span class="grid size-11 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent">
			<MagicShelfIcon icon="ns:wand-sparkles" size={24} />
		</span>
		<span class="min-w-0 flex-1">
			<span id="ms-guide-title" class="block font-serif text-2xl leading-tight">
				What are <em class="text-accent">magic shelves?</em>
			</span>
			<span class="block text-sm text-muted">Rules, all vs any, groups, five recipes to start from, sharing and Kobo.</span>
		</span>
		<Icon name="chevron_down" size={18} class="shrink-0 text-muted transition-transform duration-200 {open ? 'rotate-180' : ''}" />
	</button>

	{#if open}
		<div id="ms-guide-body" class="space-y-6 border-t border-line px-5 pt-5 pb-6 text-sm leading-relaxed">
			<p class="max-w-prose font-text text-[0.95rem]">
				A magic shelf is a saved search that looks like a shelf. You never add books to it: you describe them, and every
				book that fits stands on the shelf, including the ones you add next month.
			</p>

			<div class="grid grid-cols-1 gap-4 md:grid-cols-3">
				<div class="rounded-xl bg-surface-2/60 p-4">
					<h4 class="eyebrow mb-2">1 · A rule</h4>
					<p>
						A <strong>field</strong>, a <strong>test</strong> and a <strong>value</strong>:
						<span class="mt-2 block rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs">
							Tag · contains · <span class="text-accent">cosy</span>
						</span>
					</p>
					<p class="mt-2 text-muted">Text tests ignore case. Dates take a number of days ago (<code>30</code>) or a date (<code>2024-01-15</code>).</p>
				</div>
				<div class="rounded-xl bg-surface-2/60 p-4">
					<h4 class="eyebrow mb-2">2 · All or any</h4>
					<p><strong>All</strong> narrows: a book needs every rule. <strong>Any</strong> widens: one matching rule is enough.</p>
					<p class="mt-2 text-muted">“Unread <em>and</em> rated 4★” is all. “Fantasy <em>or</em> sci-fi” is any.</p>
				</div>
				<div class="rounded-xl bg-surface-2/60 p-4">
					<h4 class="eyebrow mb-2">3 · Groups</h4>
					<p>A <strong>+ Group</strong> is a bracket with its own all/any, so you can mix them:</p>
					<p class="mt-2 rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs">
						Unread <span class="text-accent">and</span> (fantasy <span class="text-accent">or</span> sci-fi)
					</p>
				</div>
			</div>

			<div>
				<h4 class="eyebrow mb-3">Start from a recipe</h4>
				<ul class="grid grid-cols-1 gap-2 sm:grid-cols-2">
					{#each RECIPES as recipe (recipe.name)}
						<li class="flex items-start gap-3 rounded-xl border border-line p-3">
							<span class="mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
								<MagicShelfIcon icon={recipe.icon} size={20} />
							</span>
							<span class="min-w-0 flex-1">
								<span class="block font-medium">{recipe.name}</span>
								<span class="block text-xs text-muted">{recipe.reads}</span>
								<span class="mt-1 block text-xs text-subtle italic">{recipe.teaches}</span>
							</span>
							<button type="button" class="btn-outline min-h-8 shrink-0 px-3 py-1 text-xs" onclick={() => onuse(recipe)}>
								Use
							</button>
						</li>
					{/each}
				</ul>
				<p class="mt-2 text-xs text-subtle">Using a recipe replaces the rules above; fill in a name and icon too if they’re empty.</p>
			</div>

			<dl class="grid grid-cols-1 gap-x-6 gap-y-4 border-t border-line pt-5 md:grid-cols-3">
				<div>
					<dt class="mb-1 flex items-center gap-2 font-medium"><Icon name="users" size={15} class="text-accent" /> Public or private</dt>
					<dd class="text-muted">
						Private shelves are yours alone. A public one shows for everyone, filled with the books <em>they</em> may see.
						Others can hide it; people allowed to edit public shelves can change or delete it.
					</dd>
				</div>
				<div>
					<dt class="mb-1 flex items-center gap-2 font-medium"><Icon name="download" size={15} class="text-accent" /> Kobo sync</dt>
					<dd class="text-muted">
						Your synced shelves appear on your Kobo as collections and update at its next sync. If your Kobo syncs
						only chosen shelves, their books go to the device too. Needs Kobo sync, plus magic shelf sync in CWA settings.
					</dd>
				</div>
				<div>
					<dt class="mb-1 flex items-center gap-2 font-medium"><Icon name="sparkles" size={15} class="text-accent" /> Staying current</dt>
					<dd class="text-muted">
						Results are remembered for up to 30 minutes and recounted at midnight UTC, so “last 30 days” rolls on. Saving
						new rules recounts at once; <strong>Refresh</strong> on the shelf does it on demand.
					</dd>
				</div>
			</dl>
		</div>
	{/if}
</section>
