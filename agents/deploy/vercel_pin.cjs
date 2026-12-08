// Preloaded (NODE_OPTIONS=--require) by vercel_reach.sh only when api.vercel.com does not answer from this box:
// the DNS answer for the hosts in VERCEL_PIN_HOSTS becomes VERCEL_PIN_IP — another Vercel edge, which serves the
// same API with the same certificate. This process and its children only; nothing on the box changes.
'use strict';
const dns = require('dns');

const ip = process.env.VERCEL_PIN_IP || '';
const hosts = new Set((process.env.VERCEL_PIN_HOSTS || 'api.vercel.com vercel.com')
  .split(/[\s,]+/).filter(Boolean).map((h) => h.toLowerCase().replace(/\.$/, '')));

if (/^\d{1,3}(\.\d{1,3}){3}$/.test(ip) && !dns.lookup.__vercelPin) {
  const original = dns.lookup;
  const pinned = function lookup(hostname, options, callback) {
    if (typeof options === 'function') { callback = options; options = {}; }
    if (typeof options === 'number') options = { family: options };
    const h = String(hostname || '').toLowerCase().replace(/\.$/, '');
    if (hosts.has(h) && typeof callback === 'function') {
      if (options && options.all) return process.nextTick(callback, null, [{ address: ip, family: 4 }]);
      return process.nextTick(callback, null, ip, 4);
    }
    return original.call(dns, hostname, options, callback);
  };
  pinned.__vercelPin = true;
  dns.lookup = pinned;
  const p = dns.promises;
  if (p && typeof p.lookup === 'function') {
    const originalP = p.lookup;
    p.lookup = function lookup(hostname, options) {
      const h = String(hostname || '').toLowerCase().replace(/\.$/, '');
      if (hosts.has(h)) {
        const o = typeof options === 'number' ? { family: options } : (options || {});
        return Promise.resolve(o.all ? [{ address: ip, family: 4 }] : { address: ip, family: 4 });
      }
      return originalP.call(p, hostname, options);
    };
  }
}
