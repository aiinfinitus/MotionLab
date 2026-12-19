import dnsDefault, {
  lookup as dnsLookupNamed,
  lookupService as dnsLookupServiceNamed,
  resolve as dnsResolveNamed,
  resolve4 as dnsResolve4Named,
  reverse as dnsReverseNamed,
} from 'node:dns';
import dnsPromisesDefault, {
  lookup as dnsPromisesLookupNamed,
  resolve4 as dnsPromisesResolve4Named,
} from 'node:dns/promises';
import netDefault, {
  connect as netConnectNamed,
  createConnection as netCreateConnectionNamed,
} from 'node:net';
import tlsDefault, { connect as tlsConnectNamed } from 'node:tls';
import httpDefault, {
  request as httpRequestNamed,
  get as httpGetNamed,
} from 'node:http';
import httpsDefault, {
  request as httpsRequestNamed,
  get as httpsGetNamed,
} from 'node:https';
import http2Default, { connect as http2ConnectNamed } from 'node:http2';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);

function row(moduleName, api, defaultRef, namedRef, cjsRef) {
  return {
    module: moduleName,
    api,
    default_equals_named: defaultRef === namedRef,
    cjs_equals_default: cjsRef === defaultRef,
    cjs_equals_named: cjsRef === namedRef,
    synchronized: defaultRef === namedRef && cjsRef === defaultRef,
  };
}

const rows = [
  row('node:dns', 'lookup', dnsDefault.lookup, dnsLookupNamed, require('node:dns').lookup),
  row('node:dns', 'lookupService', dnsDefault.lookupService, dnsLookupServiceNamed, require('node:dns').lookupService),
  row('node:dns', 'resolve', dnsDefault.resolve, dnsResolveNamed, require('node:dns').resolve),
  row('node:dns', 'resolve4', dnsDefault.resolve4, dnsResolve4Named, require('node:dns').resolve4),
  row('node:dns', 'reverse', dnsDefault.reverse, dnsReverseNamed, require('node:dns').reverse),
  row('node:dns/promises', 'lookup', dnsPromisesDefault.lookup, dnsPromisesLookupNamed, require('node:dns/promises').lookup),
  row('node:dns/promises', 'resolve4', dnsPromisesDefault.resolve4, dnsPromisesResolve4Named, require('node:dns/promises').resolve4),
  row('node:net', 'connect', netDefault.connect, netConnectNamed, require('node:net').connect),
  row('node:net', 'createConnection', netDefault.createConnection, netCreateConnectionNamed, require('node:net').createConnection),
  row('node:tls', 'connect', tlsDefault.connect, tlsConnectNamed, require('node:tls').connect),
  row('node:http', 'request', httpDefault.request, httpRequestNamed, require('node:http').request),
  row('node:http', 'get', httpDefault.get, httpGetNamed, require('node:http').get),
  row('node:https', 'request', httpsDefault.request, httpsRequestNamed, require('node:https').request),
  row('node:https', 'get', httpsDefault.get, httpsGetNamed, require('node:https').get),
  row('node:http2', 'connect', http2Default.connect, http2ConnectNamed, require('node:http2').connect),
];

const divergent = rows.filter((item) => !item.synchronized);
console.log(JSON.stringify({ node_version: process.version, rows, divergent }, null, 2));
process.exit(divergent.length === 0 ? 0 : 24);
