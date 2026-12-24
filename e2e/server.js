// Test-only server. It exposes only these generated pages, never the repository.
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const pages = new Map([
  ['/', 'e2e-site/index.html'],
  ['/incomplete.html', 'e2e-site/incomplete.html'],
  ['/stale.html', 'e2e-site/stale.html'],
  ['/deals.xml', 'e2e-site/deals.xml'],
  ['/live.html', 'public-dist/index.html'],
]);
http.createServer((req, res) => {
  const file = pages.get(new URL(req.url, 'http://localhost').pathname);
  if (!file || !fs.existsSync(file)) { res.writeHead(404); res.end('Not found'); return; }
  res.writeHead(200, { 'Content-Type': (file.endsWith('.xml') ? 'application/xml' : 'text/html') + '; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(fs.readFileSync(path.resolve(file)));
}).listen(8766, '127.0.0.1');
