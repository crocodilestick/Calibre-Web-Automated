import { auth } from '$api';
import { session } from './session.svelte';
import { theme, type Palette } from './theme.svelte';

/**
 * Switch palette now and save it to the signed-in user's profile so it follows them to
 * every device (guests keep it on this device only). Rolls back and returns the error
 * message when the save fails.
 */
export async function choosePalette(palette: Palette): Promise<string | null> {
	if (palette === theme.palette) return null;
	const before = theme.palette;
	theme.setPalette(palette);
	if (!session.loggedIn) return null;
	try {
		await auth.updateProfile({ theme_palette: palette });
		if (session.user) session.user.theme_palette = palette;
		return null;
	} catch (e) {
		theme.setPalette(before);
		return e instanceof Error ? e.message : String(e);
	}
}
