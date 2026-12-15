// Runtime configuration, loaded before the app. Edit on the server; no rebuild needed.
//   apiBase : where the API is served, on the platform's own origin (the load balancer sends it to the Balasuraksha VM).
//             For `npm run dev` the dev server proxies this path to the backend.
window.MAL_CONFIG = { apiBase: "/malnutrition" };
