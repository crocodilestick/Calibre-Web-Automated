<script lang="ts">
	import { metadataManager, type ManagedField, type RuleTry, type ValueRules } from '$api';
	import { FIELD_INFO, nameList } from './fields';

	// Type what a shop or a file might say, see what the book would get.
	let { field, rules }: { field: ManagedField; rules: ValueRules } = $props();
	const info = $derived(FIELD_INFO[field]);

	let typed = $state('');
	let result = $state<RuleTry | null>(null);
	let error = $state('');
	const values = $derived((field === 'tags' ? typed.split(',') : [typed]).map((v) => v.trim()).filter(Boolean));

	$effect(() => {
		void field;
		typed = '';
	});

	$effect(() => {
		void rules; // a changed rule changes the answer
		const list = values;
		if (!list.length) {
			result = null;
			error = '';
			return;
		}
		const ctrl = new AbortController();
		const timer = setTimeout(async () => {
			try {
				result = await metadataManager.rules.try(field, list, { signal: ctrl.signal });
				error = '';
			} catch (e) {
				if (ctrl.signal.aborted) return;
				result = null;
				error = e instanceof Error ? e.message : String(e);
			}
		}, 250);
		return () => {
			clearTimeout(timer);
			ctrl.abort();
		};
	});
</script>

<section aria-labelledby="mr-try">
	<h2 id="mr-try" class="mb-2 font-serif text-xl">Try it</h2>
	<label class="mb-1.5 block text-xs text-subtle" for="mr-try-box">{field === 'tags' ? 'Tags of a new book, with commas between' : `The ${info.singular} of a new book`}</label>
	<input id="mr-try-box" class="input max-sm:text-base" autocomplete="off" spellcheck="false" placeholder={field === 'tags' ? 'Fiction / Fantasy / Epic, sci-fi' : ''} bind:value={typed} />
	<div aria-live="polite">
		{#if error}
			<p class="mt-2 text-xs text-danger">{error}</p>
		{:else if result}
			<p class="mt-3 text-xs text-subtle">The book gets</p>
			{#if result.book.length}
				<ul class="mt-1 flex flex-wrap gap-1.5">
					{#each result.book as name (name)}<li class="max-w-full rounded-full border border-accent/60 bg-accent/10 px-2.5 py-0.5 text-sm text-accent [overflow-wrap:anywhere]">{name}</li>{/each}
				</ul>
			{:else}
				<p class="mt-1 text-sm text-muted italic">nothing</p>
			{/if}
			<ul class="mt-3 space-y-1 text-xs text-subtle [overflow-wrap:anywhere]">
				{#each result.results as r (r.value)}
					{@const by = r.rules.filter((name) => name.toLowerCase() !== r.value.toLowerCase())}
					{#if r.unknown.length}<li>{nameList(r.unknown)}: left out, no book has it yet</li>{/if}
					{#if !r.becomes.length && !r.unknown.length}
						<li>{#if by.length}“{r.value}” is left out (rule {nameList(by)}){:else}“{r.value}” is left out{/if}</li>
					{:else if r.becomes.length && (r.becomes.length > 1 || r.becomes[0] !== r.value)}
						<li>{#if by.length}“{r.value}” becomes {nameList(r.becomes)} (rule {nameList(by)}){:else}“{r.value}” becomes {nameList(r.becomes)}{/if}</li>
					{/if}
				{/each}
			</ul>
		{/if}
	</div>
</section>
