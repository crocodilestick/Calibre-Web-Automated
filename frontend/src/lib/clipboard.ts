/**
 * Copy text to the clipboard. The Clipboard API only exists on HTTPS and localhost, and
 * many CWA installs are opened over plain HTTP on a LAN address; there the older
 * execCommand('copy') on a hidden textarea still works, so that is the fallback.
 * Throws when neither way copies.
 */
export async function copyText(text: string): Promise<void> {
	if (window.isSecureContext && navigator.clipboard) {
		try {
			await navigator.clipboard.writeText(text);
			return;
		} catch {
			// Permission refused or no focus: try the fallback.
		}
	}
	const area = document.createElement('textarea');
	area.value = text;
	area.setAttribute('readonly', '');
	area.style.position = 'fixed';
	area.style.top = '0';
	area.style.left = '0';
	area.style.opacity = '0';
	const active = document.activeElement as HTMLElement | null;
	document.body.appendChild(area);
	area.select();
	area.setSelectionRange(0, text.length);
	let ok = false;
	try {
		ok = document.execCommand('copy');
	} finally {
		area.remove();
		active?.focus?.();
	}
	if (!ok) throw new Error('Copy failed');
}
