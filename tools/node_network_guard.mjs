// Guarda processual de rede Node para testes offline.
// Nao e isolamento de sistema operacional nem cobre processos nativos filhos.

import http from 'node:http';
import http2 from 'node:http2';
import https from 'node:https';
import net from 'node:net';
import dns from 'node:dns';
import dnsPromises from 'node:dns/promises';
import dgram from 'node:dgram';
import tls from 'node:tls';
import { syncBuiltinESMExports } from 'node:module';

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

function allowExternal() {
  return process.env.MOTIONLAB_ALLOW_EXTERNAL_NETWORK === '1';
}

function offlineError(operation, host, port) {
  const err = new Error(`rede externa bloqueada no harness offline (${operation} para ${host}${port ? `:${port}` : ''})`);
  err.name = 'OfflineNetworkError';
  err.code = 'MOTIONLAB_OFFLINE_NETWORK';
  return err;
}

function record(operation, host, port, outcome) {
  attempts.push({ operation, host: hostText(host) || '<unspecified>', port: port ?? null, outcome });
}

function check(operation, host, port) {
  const text = hostText(host);
  if (!text || isLoopback(text)) {
    record(operation, text || '<unspecified>', port, 'allowed-loopback');
    return null;
  }
  if (allowExternal()) {
    record(operation, text, port, 'allowed-external-opt-in');
    return null;
  }
  record(operation, text, port, 'blocked');
  return offlineError(operation, text, port);
}

function splitHostPort(host, fallbackPort) {
  const text = hostText(host);
  const match = text.match(/^([^:]+):(\d+)$/);
  if (match) return { host: match[1], port: Number(match[2]) };
  return { host: text, port: fallbackPort };
}

function requestHost(options, fallbackProtocol) {
  if (typeof options === 'string' || options instanceof URL) {
    const url = new URL(String(options));
    return { host: url.hostname, port: Number(url.port || (url.protocol === 'https:' ? 443 : 80)), protocol: url.protocol };
  }
  const rawHost = options?.hostname || options?.host || 'localhost';
  const protocol = options?.protocol || fallbackProtocol;
  const fallbackPort = Number(options?.port || (protocol === 'https:' ? 443 : 80));
  const parsed = splitHostPort(rawHost, fallbackPort);
  return { host: parsed.host, port: parsed.port, protocol };
}

function authorityHost(authority) {
  const text = String(authority || '');
  const url = text.includes('://') ? new URL(text) : new URL(`http://${text}`);
  return {
    host: url.hostname,
    port: Number(url.port || (url.protocol === 'https:' ? 443 : 80)),
    protocol: url.protocol,
  };
}

function parseConnectArgs(args) {
  const first = args[0];
  if (typeof first === 'object' && first !== null) {
    if (first.path) return { host: 'localhost', port: null, localIpc: true };
    const rawHost = first.host || first.hostname || 'localhost';
    const parsed = splitHostPort(rawHost, first.port ?? null);
    return { host: parsed.host, port: parsed.port, localIpc: false, socket: first.socket };
  }
  if (typeof first === 'number') {
    return { host: typeof args[1] === 'string' ? args[1] : 'localhost', port: first, localIpc: false };
  }
  if (typeof first === 'string') {
    return { host: 'localhost', port: null, localIpc: true };
  }
  return { host: 'localhost', port: null, localIpc: false };
}

function parseDgramSendArgs(args) {
  for (let index = args.length - 1; index > 0; index -= 1) {
    if (typeof args[index] === 'string' && typeof args[index - 1] === 'number') {
      return { host: args[index], port: args[index - 1] };
    }
  }
  return { host: null, port: null };
}

function patchCallbackDnsMethod(owner, method, operationPrefix = 'dns') {
  if (typeof owner[method] !== 'function') return;
  const original = owner[method];
  owner[method] = function patchedDnsMethod(hostname, ...rest) {
    const err = check(`${operationPrefix}-${method.toLowerCase()}`, hostname, null);
    if (err) throw err;
    return original.call(this, hostname, ...rest);
  };
}

function patchPromiseDnsMethod(owner, method, operationPrefix = 'dns-promises') {
  if (typeof owner[method] !== 'function') return;
  const original = owner[method];
  owner[method] = function patchedPromiseDnsMethod(hostname, ...rest) {
    const err = check(`${operationPrefix}-${method.toLowerCase()}`, hostname, null);
    if (err) return Promise.reject(err);
    return original.call(this, hostname, ...rest);
  };
}

const dnsCallbackMethods = [
  'lookup', 'lookupService', 'resolve', 'resolve4', 'resolve6', 'resolveAny',
  'resolveCaa', 'resolveCname', 'resolveMx', 'resolveNaptr', 'resolveNs',
  'resolvePtr', 'resolveSoa', 'resolveSrv', 'resolveTlsa', 'resolveTxt', 'reverse',
];
for (const method of dnsCallbackMethods) patchCallbackDnsMethod(dns, method, 'dns');
if (dns.Resolver?.prototype) {
  for (const method of dnsCallbackMethods) patchCallbackDnsMethod(dns.Resolver.prototype, method, 'dns-resolver');
}
const dnsPromisesTargets = [...new Set([dns.promises, dnsPromises].filter(Boolean))];
for (const target of dnsPromisesTargets) {
  for (const method of dnsCallbackMethods) patchPromiseDnsMethod(target, method, 'dns-promises');
}
const dnsPromiseResolverPrototypes = [...new Set(
  dnsPromisesTargets.map((target) => target.Resolver?.prototype).filter(Boolean),
)];
for (const prototype of dnsPromiseResolverPrototypes) {
  for (const method of dnsCallbackMethods) patchPromiseDnsMethod(prototype, method, 'dns-promises-resolver');
}

const originalFetch = globalThis.fetch;
if (typeof originalFetch === 'function') {
  globalThis.fetch = async (input, init) => {
    const { host, port } = requestHost(input instanceof Request ? input.url : input, 'https:');
    const err = check('fetch', host, port);
    if (err) throw err;
    return originalFetch(input, init);
  };
}

for (const [mod, protocol, operation] of [[http, 'http:', 'http-request'], [https, 'https:', 'https-request']]) {
  for (const method of ['request', 'get']) {
    if (typeof mod[method] !== 'function') continue;
    const original = mod[method];
    mod[method] = (options, ...rest) => {
      const { host, port } = requestHost(options, protocol);
      const err = check(operation, host, port);
      if (err) throw err;
      return original(options, ...rest);
    };
  }
}

if (typeof http2.connect === 'function') {
  const originalHttp2Connect = http2.connect;
  http2.connect = function patchedHttp2Connect(authority, ...rest) {
    const target = authorityHost(authority);
    const err = check('http2-connect', target.host, target.port);
    if (err) throw err;
    return originalHttp2Connect.call(this, authority, ...rest);
  };
}

function patchNetFactory(method) {
  if (typeof net[method] !== 'function') return;
  const original = net[method];
  net[method] = function patchedNetFactory(...args) {
    const target = parseConnectArgs(args);
    const err = target.localIpc ? null : check('tcp-connect', target.host, target.port);
    if (err) throw err;
    return original.apply(this, args);
  };
}
patchNetFactory('connect');
patchNetFactory('createConnection');

const originalSocketConnect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function patchedConnect(...args) {
  const target = parseConnectArgs(args);
  const err = target.localIpc ? null : check('tcp-connect', target.host, target.port);
  if (err) throw err;
  return originalSocketConnect.apply(this, args);
};

const originalTlsConnect = tls.connect;
tls.connect = function patchedTlsConnect(...args) {
  const target = parseConnectArgs(args);
  const err = target.localIpc ? null : check('tls-connect', target.host, target.port);
  if (err) throw err;
  return originalTlsConnect.apply(this, args);
};

const originalDgramSend = dgram.Socket.prototype.send;
dgram.Socket.prototype.send = function patchedDgramSend(...args) {
  const target = parseDgramSendArgs(args);
  if (target.host) {
    const err = check('udp-send', target.host, target.port);
    if (err) throw err;
  }
  return originalDgramSend.apply(this, args);
};

const originalDgramConnect = dgram.Socket.prototype.connect;
dgram.Socket.prototype.connect = function patchedDgramConnect(port, ...rest) {
  const host = typeof rest[0] === 'string' ? rest[0] : 'localhost';
  const err = check('udp-connect', host, port);
  if (err) throw err;
  return originalDgramConnect.call(this, port, ...rest);
};

const OriginalWebSocket = globalThis.WebSocket;
if (typeof OriginalWebSocket === 'function') {
  globalThis.WebSocket = class GuardedWebSocket extends OriginalWebSocket {
    constructor(url, ...rest) {
      const parsed = new URL(String(url));
      const port = Number(parsed.port || (parsed.protocol === 'wss:' ? 443 : 80));
      const err = check('websocket-connect', parsed.hostname, port);
      if (err) throw err;
      super(url, ...rest);
    }
  };
}

syncBuiltinESMExports();

const coverage = {
  mode: 'processual-node',
  os_isolation_complete: false,
  builtin_esm_exports_synchronized: true,
  limitations: [
    'referencias de funcoes/sockets capturadas antes da importacao do guarda',
    'addons nativos que nao usam as APIs publicas Node instrumentadas',
    'processos filhos que nao herdam NODE_OPTIONS/--import',
    'sockets preexistentes passados explicitamente para TLS ou outros wrappers',
    'factories createConnection customizados/agents que encapsulem sockets preexistentes ou codigo nativo',
    'servidores DNS customizados podem exigir isolamento operacional para garantia completa',
    'resolucao loopback/reverse depende do resolver do sistema operacional',
    'worker threads ou processos iniciados sem herdar o carregamento do guarda',
  ],
};
globalThis.__motionlabNetworkCoverage = coverage;

export { attempts, isLoopback, coverage };
