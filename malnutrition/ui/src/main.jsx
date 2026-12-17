// Stand-alone page (npm run dev, or /<app>/index.html): the app is its own page and keeps its route in the URL hash.
// Inside the platform page the tab calls mount() from embed.jsx instead.
import { mount } from './embed.jsx';

mount(document.getElementById('app'), { embedded: false });
