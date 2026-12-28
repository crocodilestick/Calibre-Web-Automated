// A client-rendered SPA: Flask serves the static build, the API does the rest.
import '$lib/i18n'; // dates and numbers in the app's language, before any page draws

export const ssr = false;
export const prerender = false;
export const trailingSlash = 'ignore';
