'use strict';

// Legacy /ui/accounts.js path retained cleanly for compatibility; unified routes load /ui/app.js.
if (typeof window !== 'undefined' && !document.querySelector('script[src="/ui/app.js"]')) {
  const s = document.createElement('script');
  s.src = '/ui/app.js';
  s.type = 'module';
  document.head.append(s);
}
