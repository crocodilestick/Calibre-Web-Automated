import { api, type RequestOptions } from './client';
import type { MyAvatar } from './types';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

/** Fired on window after the current user's picture changes, so the sidebar can refresh. */
export const AVATAR_EVENT = 'cwa:avatar-changed';

/** Profile pictures (classic /me/profile-picture and /user_profiles.json). Writes are admin-only. */
export const avatars = {
	me: (opts?: Opts) => api.get<MyAvatar>('/avatars/me', undefined, opts),
	all: (opts?: Opts) => api.get<{ items: Record<string, string> }>('/avatars', undefined, opts),
	/** image_data: a PNG/JPEG data: URI, at most 500 KB decoded. username "me" is the current user. */
	set: (username: string, imageData: string) =>
		api.put<{ name: string; image: string }>(`/avatars/${encodeURIComponent(username)}`, { image_data: imageData }),
	remove: (username: string) => api.delete<void>(`/avatars/${encodeURIComponent(username)}`)
};
