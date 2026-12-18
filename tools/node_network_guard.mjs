// Guarda processual de rede Node para testes offline.
// Nao e isolamento de sistema operacional nem cobre processos nativos filhos.

import http from 'node:http';
import https from 'node:https';
import net from 'node:net';
import dns from 'node:dns';

const attempts = [];
globalThis.__motionlabNetworkAttempts = attempts;

function hostText(host) {
  return String(host || '').trim().replace(/^\[|\]$/g, '').replace(/\.$/, '').toLowerCase();
}

function isLoopback(host) {
  const text = hostText(host);
  if (text === 'localhost' || text === 'ip6-localhost' || text === '::1') return true;
  if (/^127(?:\.\d{1,3}){3}$/.test(text)) return true;
  return false;
}

function offlineError(operation, host, port) {
  const err = new Error(`rede externa bloqueada no harness offline (${operation} para ${host}${port ? `:${port}` : ''})`);
  err.name = 'OfflineNetworkError';
  err.code = 'MOTIONLAB_OFFLINE_NETWORK';
  return err;
}

function check(operation, host, port) {
  const text = hostText(host);
  if (!text || isLoopback(text)) {
    attempts.push({ operation, host: text || '<unspecified>', port: port ?? null, outcome: 'allowed-loopback' });
    return null;
  }
  attempts.push({ operation, host: text, port: port ?? null, outcome: 'blocked' });
  return offlineError(operation, text, port);
}

function requestHost(options, fallbackProtocol) {
  if (typeof options === 'string' || options instanceof URL) {
    const url = new URL(String(options));
    return { host: url.hostname, port: Number(url.port || (url.protocol === 'https:' ? 443 : 80)), protocol: url.protocol };
  }
  const host = options?.hostname || options?.host || 'localhost';
  const protocol = options?.protocol || fallbackProtocol;
  const port = Number(options?.port || (protocol === 'https:' ? 443 : 80));
  return { host, port, protocol };
}

const originalFetch = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  const { host, port } = requestHost(input instanceof Request ? input.url : input, 'https:');
  const err = check('fetch', host, port);
  if (err) throw err;
  return originalFetch(input, init);
};

for (const [mod, protocol, operation] of [[http, 'http:', 'http-request'], [https, 'https:', 'https-request']]) {
  const originalRequest = mod.request;
  mod.request = (options, ...rest) => {
    const { host, port } = requestHost(options, protocol);
    const err = check(operation, host, port);
    if (err) throw err;
    return originalRequest(options, ...rest);
  };
}

const originalSocketConnect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function patchedConnect(...args) {
  const first = args[0];
  let host = 'localhost';
  let port = null;
  if (typeof first === 'object' && first !== null) {
    host = first.host || first.hostname || host;
    port = first.port ?? null;
  } else if (typeof args[1] === 'string') {
    port = first;
    host = args[1];
  }
  const err = check('tcp-connect', host, port);
  if (err) throw err;
  return originalSocketConnect.apply(this, args);
};

const originalLookup = dns.lookup;
dns.lookup = function patchedLookup(hostname, ...rest) {
  const err = check('dns-resolve', hostname, null);
  if (err) throw err;
  return originalLookup(hostname, ...rest);
};

export { attempts, isLoopback };
