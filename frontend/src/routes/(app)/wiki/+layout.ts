import { wiki } from '$lib/state/wiki.svelte';
import type { LayoutLoad } from './$types';

export const load: LayoutLoad = async () => ({ pages: await wiki.loadPages() });
