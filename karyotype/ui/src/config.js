// On the platform the load balancer sends /karyotype/ (same origin) to the KaryoAI VM (`npm run dev` proxies it too).
export const API_BASE = String(import.meta.env.VITE_API_BASE || '/karyotype/api/v1').replace(/\/+$/, '');
export const API_ORIGIN = typeof window !== 'undefined' ? new URL(API_BASE, window.location.origin).href : API_BASE;
export const MAX_MB = 25;
export const LOGO = import.meta.env.BASE_URL + 'tanuh_logo.png';
// true inside the "KaryoAI" tab of the platform page, which already has its own header and footer
export const EMBEDDED = typeof window !== 'undefined' && window.self !== window.top;
