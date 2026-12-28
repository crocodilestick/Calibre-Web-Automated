<script lang="ts">
	import { base } from '$app/paths';
	import Icon from '$lib/components/Icon.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { WEBLATE } from '$lib/i18n';
	import { DISCORD, KOFI, PROVIDERS_REPO, REPO } from '$lib/links';

	type Way = { title: string; text: string; hue: string; links: { label: string; href: string }[] };

	const HELP: Way[] = [
		{
			title: 'Translate the app',
			text: 'Correct a sentence or add your language, in the browser. No coding needed.',
			hue: '#2f4f6b',
			links: [{ label: 'Open Weblate', href: WEBLATE }]
		},
		{
			title: 'Work on CWA itself',
			text: 'Code, design and documentation are all welcome. The contributing guide says where to start.',
			hue: '#7a2e2a',
			links: [
				{ label: 'Contributing guide', href: `${REPO}/blob/main/CONTRIBUTING.md` },
				{ label: 'CWA on GitHub', href: REPO }
			]
		},
		{
			title: 'Add a metadata provider',
			text: 'Know a bookshop or national library CWA can’t search yet? Providers live in their own repository, and any admin can install them from Settings.',
			hue: '#2f5a4f',
			links: [{ label: 'Providers on GitHub', href: PROVIDERS_REPO }]
		},
		{
			title: 'Report a bug or suggest an idea',
			text: 'A clear report is worth as much as a fix. Search first, in case someone got there before you.',
			hue: '#5a3a5c',
			links: [{ label: 'Open an issue', href: `${REPO}/issues/new/choose` }]
		}
	];
	const ASK: Way[] = [
		{
			title: 'Read the wiki',
			text: 'Every setting explained, for the version you run.',
			hue: '#5b4a1f',
			links: [{ label: 'Open the wiki', href: `${base}/wiki` }]
		},
		{
			title: 'Ask on Discord',
			text: 'Questions, ideas and other people who run CWA.',
			hue: '#3a4a6b',
			links: [{ label: 'Join the Discord', href: DISCORD }]
		}
	];
</script>

<svelte:head><title>Support · Admin</title></svelte:head>

{#snippet out(href: string, label: string, look: string)}
	{#if href.startsWith('https:')}
		<a class={look} {href} target="_blank" rel="noopener noreferrer">{label}<Icon name="external" size={14} /></a>
	{:else}
		<a class={look} {href}>{label}</a>
	{/if}
{/snippet}

{#snippet ways(list: Way[])}
	<ul class="divide-y divide-line">
		{#each list as way (way.title)}
			<li class="flex flex-wrap items-center gap-x-6 gap-y-3 py-4 first:pt-0 last:pb-0">
				<div class="flex min-w-0 flex-1 basis-72 items-center gap-4">
					<span class="h-11 w-3 shrink-0 rounded-[2px] shadow-[0_0_0_1px_var(--color-edge)]" style="background:{way.hue}" aria-hidden="true"></span>
					<div class="min-w-0">
						<h3 class="font-medium">{way.title}</h3>
						<p class="mt-0.5 text-sm text-muted">{way.text}</p>
					</div>
				</div>
				<div class="flex flex-wrap gap-2 pl-7 sm:pl-0">
					{#each way.links as link (link.href)}{@render out(link.href, link.label, 'btn-outline')}{/each}
				</div>
			</li>
		{/each}
	</ul>
{/snippet}

<Section title="Buy the project a coffee" description="CWA is free, with no paid tier, and it stays that way">
	<div class="flex flex-wrap items-center justify-between gap-4">
		<p class="max-w-prose min-w-0 flex-1 basis-72 text-muted">If CWA saves you time, a coffee on Ko-fi pays for test e-readers, hosting and development tools.</p>
		{@render out(KOFI, 'Donate on Ko-fi', 'btn-primary')}
	</div>
</Section>

<Section title="Lend a hand" description="Ways to help that cost nothing">
	{@render ways(HELP)}
</Section>

<Section title="Get help" description="When something doesn't work the way you expect">
	{@render ways(ASK)}
</Section>
