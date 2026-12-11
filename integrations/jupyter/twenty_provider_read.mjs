// Read-only Twenty provider probe for the SalesPipeline Journal.
// Uses the installed fpl.twenty provider and its Geode-backed credential path.
// Never prints credential material and never performs a write operation.
import { loadProviders, invokeProvider, publicProvider } from '/home/ajmwagar/src/theseus-repl/scripts/mcp-provider-registry.mjs';

const provider = loadProviders().find(p => p.id === 'twenty');
const out = { schema: 'soil.jupyter.twenty_read.v1', provider: provider ? publicProvider(provider) : null };
if (!provider || !provider.available) {
  out.available = false;
  out.error = provider?.reason || 'twenty provider unavailable';
  console.log(JSON.stringify(out));
  process.exit(0);
}
const auth = { tenant: 'fpl', principal: process.env.TWENTY_PRINCIPAL || 'avery@fpl.dev', subject: process.env.TWENTY_SUBJECT || 'avery@fpl.dev' };
try {
  const described = await invokeProvider({ provider, operation: 'describe-object', arguments: { object: 'opportunity' }, auth, timeoutMs: 30000 });
  out.available = true;
  out.described = described;
  const searched = await invokeProvider({ provider, operation: 'search', arguments: { object: 'opportunity', filters: [], limit: 60 }, auth, timeoutMs: 30000 });
  out.records = searched;
} catch (error) {
  out.available = false;
  out.error = String(error?.message || error);
}
console.log(JSON.stringify(out));
