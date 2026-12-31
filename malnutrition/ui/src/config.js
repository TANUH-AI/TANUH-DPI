// Runtime settings come from public/config.js (window.MAL_CONFIG), so the server can change them without a rebuild.
// On the platform the load balancer sends /malnutrition/ (same origin) to the Balsuraksha VM (`npm run dev` proxies it too).
const c = (typeof window !== 'undefined' && window.MAL_CONFIG) || {};
export const API_BASE = String(c.apiBase || '/malnutrition').replace(/\/+$/, '');
export const API_ORIGIN = typeof window !== 'undefined' ? new URL(API_BASE, window.location.origin).href.replace(/\/+$/, '') : API_BASE;
export const MAX_MB = 25;
export const LOGO = (typeof import.meta !== 'undefined' && import.meta.env ? import.meta.env.BASE_URL : './') + 'tanuh_logo.png';
// Set by the desktop app (desktop/launcher.py): no API and download pages, downloads through a Save dialog.
export const DESKTOP = typeof window !== 'undefined' && window.TANUH_DESKTOP === true;
