import { createContext } from 'react';

// The element that hosts the app (a shadow root's host). Page-level state classes ("busy", "expired") go on it,
// because inside the platform page there is no <body> of our own.
export const HostContext = createContext(null);
