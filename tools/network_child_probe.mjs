import http from 'node:http';
import http2 from 'node:http2';
import https from 'node:https';
import net from 'node:net';
import dns from 'node:dns';
import dgram from 'node:dgram';
import tls from 'node:tls';

const kind = process.argv[2] || 'tcp';
const dnsHost = 'example.com';
// RFC 5737 TEST-NET-1: probes de conexao nao dependem de DNS e nao alcancam servico real.
const connectHost = '192.0.2.1';

function classify(err) {
  const payload = { kind, error_type: err?.name || 'unknown', blocked: err?.name === 'OfflineNetworkError' };
  console.log(JSON.stringify(payload));
  process.exit(payload.blocked ? 23 : 24);
}

function success() {
  process.exit(0);
}

try {
  if (kind === 'dns') {
    dns.lookup(dnsHost, (err) => (err ? classify(err) : success()));
  } else if (kind === 'dns-resolve') {
    dns.resolve(dnsHost, (err) => (err ? classify(err) : success()));
  } else if (kind === 'dns-promises') {
    dns.promises.resolve(dnsHost).then(success, classify);
  } else if (kind === 'dns-reverse') {
    dns.reverse(connectHost, (err) => (err ? classify(err) : success()));
  } else if (kind === 'dns-lookup-service') {
    dns.lookupService(connectHost, 80, (err) => (err ? classify(err) : success()));
  } else if (kind === 'dns-promises-lookup-service') {
    dns.promises.lookupService(connectHost, 80).then(success, classify);
  } else if (kind === 'tcp' || kind === 'net-connect') {
    net.connect({ host: connectHost, port: 80 });
    success();
  } else if (kind === 'net-create-connection') {
    net.createConnection({ host: connectHost, port: 80 });
    success();
  } else if (kind === 'net-socket-prototype') {
    new net.Socket().connect({ host: connectHost, port: 80 });
    success();
  } else if (kind === 'tls') {
    tls.connect({ host: connectHost, port: 443, servername: dnsHost });
    success();
  } else if (kind === 'udp-send') {
    const socket = dgram.createSocket('udp4');
    socket.send(Buffer.from('probe'), 53, connectHost, () => {});
    success();
  } else if (kind === 'udp-send-extended') {
    const socket = dgram.createSocket('udp4');
    const payload = Buffer.from('probe');
    socket.send(payload, 0, payload.length, 53, connectHost, () => {});
    success();
  } else if (kind === 'udp-connect') {
    const socket = dgram.createSocket('udp4');
    socket.connect(53, connectHost);
    success();
  } else if (kind === 'http' || kind === 'websocket-http-upgrade') {
    const headers = kind === 'websocket-http-upgrade' ? { Connection: 'Upgrade', Upgrade: 'websocket' } : {};
    http.request({ host: connectHost, port: 80, path: '/', headers }, success);
    success();
  } else if (kind === 'http-get') {
    http.get({ host: connectHost, port: 80, path: '/' }, success);
    success();
  } else if (kind === 'https-request') {
    https.request({ host: connectHost, port: 443, path: '/' }, success);
    success();
  } else if (kind === 'https-get') {
    https.get({ host: connectHost, port: 443, path: '/' }, success);
    success();
  } else if (kind === 'http2') {
    http2.connect(`http://${connectHost}:80`);
    success();
  } else if (kind === 'fetch') {
    fetch(`http://${connectHost}/`).then(success, classify);
  } else if (kind === 'websocket') {
    if (typeof WebSocket !== 'function') process.exit(25);
    new WebSocket(`ws://${connectHost}:80/`);
    success();
  } else {
    process.exit(25);
  }
} catch (err) {
  classify(err);
}
