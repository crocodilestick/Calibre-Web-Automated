import { base } from '$app/paths';

/** The path prefix a reverse proxy serves CWA under ("/cwa"), usually ''. For addresses
 * outside the app: `${root}/api/v1`, `${root}/static`. The server fills in `base`. */
export const root: string = base;
