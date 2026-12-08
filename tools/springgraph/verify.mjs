import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { spawn } from 'node:child_process';
import { DatabaseSync } from 'node:sqlite';
import { root, upstream, env } from './run.mjs';

function javaFiles(directory) {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap(entry => {
    const file = path.join(directory, entry.name);
    return entry.isDirectory() ? javaFiles(file) : file.endsWith('.java') ? [file] : [];
  });
}

function client(args) {
  const child = spawn(process.execPath, ['--liftoff-only', ...args], {
    cwd: root, env: { ...env, SPRINGKG_PROJECT_PATH: root }, windowsHide: true,
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  const pending = new Map();
  let nextId = 1;
  let stderr = '';
  child.stderr.on('data', chunk => { stderr += chunk; });
  const lines = readline.createInterface({ input: child.stdout });
  lines.on('line', line => {
    let result;
    try { result = JSON.parse(line); } catch { return; }
    const request = pending.get(result.id);
    if (!request) return;
    clearTimeout(request.timer);
    pending.delete(result.id);
    if (result.error) request.reject(new Error(JSON.stringify(result.error)));
    else request.resolve(result.result);
  });
  child.on('error', error => {
    for (const request of pending.values()) { clearTimeout(request.timer); request.reject(error); }
    pending.clear();
  });
  return {
    call(method, params = {}) {
      const id = nextId++;
      return new Promise((resolve, reject) => {
        const timer = setTimeout(() => { pending.delete(id); reject(new Error(`MCP timeout: ${method}: ${stderr}`)); }, 30000);
        pending.set(id, { resolve, reject, timer });
        child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n');
      });
    },
    initialized() { child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n'); },
    close() { lines.close(); child.kill(); },
  };
}

const graph = new DatabaseSync(path.join(root, '.springgraph/springgraph.db'), { readOnly: true });
const rows = graph.prepare('SELECT path FROM files').all();
const paths = new Set(rows.map(row => row.path.replaceAll('\\', '/')));
const sourceFiles = javaFiles(path.join(root, 'src'));
const missing = sourceFiles.map(file => path.relative(root, file).replaceAll('\\', '/')).filter(file => !paths.has(file));
assert.deepEqual(missing, [], 'All current Java source and test files must be indexed');
assert.equal([...paths].some(file => file.startsWith('.springgraph/') || file.includes('/node_modules/')), false,
  'The graph must exclude its own runtime and dependencies');
const count = table => Number(graph.prepare(`SELECT count(*) AS n FROM ${table}`).get().n);
const report = {
  checkedAt: new Date().toISOString(),
  upstreamRevision: 'f9b30577a4f735012326f715d6dc2a66f66e5404',
  graph: { files: count('files'), nodes: count('nodes'), edges: count('edges'), javaFiles: sourceFiles.length },
  checks: { allJavaFilesIndexed: true, toolSourceExcluded: true },
};
graph.close();

const rpc = client([path.join(upstream, 'dist/bin/springgraph.js'), 'serve', '--mcp', '--no-watch', '--path', root]);
try {
  await rpc.call('initialize', { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'hm-dianping-verification', version: '1.0' } });
  rpc.initialized();
  const catalog = await rpc.call('tools/list');
  assert(catalog.tools.some(tool => tool.name === 'springgraph_explore'));
  const result = await rpc.call('tools/call', { name: 'springgraph_explore',
    arguments: { query: 'ShopController searchShops ShopServiceImpl', maxFiles: 3, projectPath: root } });
  assert(!result.isError);
  const content = result.content.map(block => block.text || '').join('\n');
  assert(content.includes('ShopController.java') && content.includes('ShopServiceImpl.java') && content.includes('searchShops'));
  report.checks.mcpHandshakeAndSourceQuery = true;
  report.mcpTools = catalog.tools.map(tool => tool.name);
} finally { rpc.close(); }

const semantic = new DatabaseSync(path.join(root, '.springgraph/springkg.db'), { readOnly: true });
report.springSemantic = {
  endpoints: Number(semantic.prepare('SELECT count(*) AS n FROM spring_endpoints').get().n),
  sqlStatements: Number(semantic.prepare('SELECT count(*) AS n FROM spring_sql_statements').get().n),
  enabledByDefault: false,
  limitation: 'The upstream seeder misses annotated method parameters and MapperScan-only mapper interfaces. Do not interpret missing edges as absent business behavior.',
};
semantic.close();

const response = await fetch('http://127.0.0.1:4000/api/architecture/profiles', { signal: AbortSignal.timeout(10000) });
assert(response.ok);
assert.equal((await response.json()).profileId, 'spring-cloud');
report.checks.webArchitectureApi = true;
fs.writeFileSync(path.join(root, '.springgraph/verification.json'), JSON.stringify(report, null, 2) + '\n');
console.log(JSON.stringify(report, null, 2));
