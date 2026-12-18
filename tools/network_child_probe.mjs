import http from 'node:http';
import net from 'node:net';
import dns from 'node:dns';

const kind = process.argv[2] || 'tcp';
const host = 'example.com';

function classify(err) {
  const payload = { kind, error_type: err?.name || 'unknown', blocked: err?.name === 'OfflineNetworkError' };
  console.log(JSON.stringify(payload));
  process.exit(payload.blocked ? 23 : 24);
}

try {
  if (kind === 'dns') {
    try {
      dns.lookup(host, (err) => {
        if (err) classify(err);
        else process.exit(0);
      });
    } catch (err) {
      classify(err);
    }
  } else if (kind === 'tcp') {
    try {
      net.connect({ host, port: 80 });
      process.exit(0);
    } catch (err) {
      classify(err);
    }
  } else if (kind === 'http' || kind === 'websocket') {
    try {
      const headers = kind === 'websocket' ? { Connection: 'Upgrade', Upgrade: 'websocket' } : {};
      http.request({ host, port: 80, path: '/', headers }, () => process.exit(0));
      process.exit(0);
    } catch (err) {
      classify(err);
    }
  } else if (kind === 'fetch') {
    fetch(`http://${host}/`).then(() => process.exit(0), classify);
  } else {
    process.exit(25);
  }
} catch (err) {
  classify(err);
}
