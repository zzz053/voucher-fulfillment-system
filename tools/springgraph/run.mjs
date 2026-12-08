import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { spawn, spawnSync } from 'node:child_process';

export const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
export const upstream = path.join(root, '.springgraph/upstream');
export const env = { ...process.env, SPRINGGRAPH_TELEMETRY: '0', SPRINGGRAPH_NO_GIT: '1' };
const cli = path.join(upstream, 'dist/bin/springgraph.js');
const stateFile = path.join(root, '.springgraph/web-process.json');
const command = process.argv[2] || 'status';
const extra = process.argv.slice(3);

export function runCli(args) {
  const result = spawnSync(process.execPath, ['--liftoff-only', cli, ...args], {
    cwd: root, env, stdio: 'inherit', windowsHide: true,
  });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`SpringGraph exited with ${result.status}`);
}

export async function seedSpring() {
  const { SpringDatabase } = await import(pathToFileURL(path.join(upstream, 'packages/springkg-core/dist/db/spring-db.js')));
  const { SpringkgSeeder } = await import(pathToFileURL(path.join(upstream, 'packages/springkg-core/dist/seed/springkg-seeder.js')));
  const database = SpringDatabase.initialize(root);
  try {
    const result = await new SpringkgSeeder().seed(database.getDb(), root);
    console.log('Spring semantic index:', JSON.stringify(result));
    return result;
  } finally {
    database.close();
  }
}

async function main() {
  if (!fs.existsSync(cli)) throw new Error('Run npm --prefix tools/springgraph run setup first.');
  if (command === 'index') {
    runCli([fs.existsSync(path.join(root, '.springgraph/springgraph.db')) ? 'index' : 'init', root,
      '--threads', '2', '--ram', '1024']);
    await seedSpring();
  } else if (command === 'status') {
    runCli(['status', root]);
  } else if (command === 'web') {
    runCli(['web', root, '--host', '127.0.0.1', ...extra]);
  } else if (command === 'start') {
    if (fs.existsSync(stateFile)) {
      const state = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
      try { process.kill(state.pid, 0); console.log(`Web process already running: ${state.pid}`); return; }
      catch { /* previous process exited */ }
    }
    const out = fs.openSync(path.join(root, '.springgraph/web.log'), 'a');
    const err = fs.openSync(path.join(root, '.springgraph/web-error.log'), 'a');
    const child = spawn(process.execPath, ['--liftoff-only', cli, 'web', root,
      '--host', '127.0.0.1', '--port', '4000', '--no-open'], {
      cwd: root, env, detached: true, windowsHide: true, stdio: ['ignore', out, err],
    });
    child.on('error', error => { console.error(error); process.exitCode = 1; });
    child.unref();
    fs.closeSync(out);
    fs.closeSync(err);
    fs.writeFileSync(stateFile, JSON.stringify({ pid: child.pid, startedAt: new Date().toISOString() }));
    console.log(`SpringGraph starting at http://127.0.0.1:4000 (PID ${child.pid})`);
  } else if (command === 'stop') {
    if (!fs.existsSync(stateFile)) { console.log('No managed Web process.'); return; }
    const state = JSON.parse(fs.readFileSync(stateFile, 'utf8'));
    // Refuse to stop a recycled PID belonging to a different program.
    if (process.platform !== 'win32') throw new Error('Stop the foreground web command with Ctrl+C on this platform.');
    const check = spawnSync('pwsh', ['-NoProfile', '-Command',
      `(Get-CimInstance Win32_Process -Filter 'ProcessId = ${Number(state.pid)}').CommandLine`], { encoding: 'utf8', windowsHide: true });
    if (check.status !== 0) throw new Error('Cannot verify the Web process.');
    const line = check.stdout.trim();
    if (line && (!line.includes(cli) || !line.includes('--no-open'))) throw new Error('Saved PID belongs to another process.');
    if (line) process.kill(state.pid);
    fs.unlinkSync(stateFile);
    console.log('SpringGraph Web stopped.');
  } else if (command === 'mcp') {
    const entry = path.join(upstream, 'packages/springkg-mcp/dist/bin/springkg-mcp.js');
    const result = spawnSync(process.execPath, ['--liftoff-only', entry], {
      cwd: root, env: { ...env, SPRINGKG_PROJECT_PATH: root }, stdio: 'inherit', windowsHide: true,
    });
    if (result.error) throw result.error;
    process.exitCode = result.status ?? 1;
  } else if (command === 'query' || command === 'explore') {
    runCli([command, ...extra]);
  } else {
    throw new Error('Commands: index, status, web, start, stop, mcp, query, explore');
  }
}

if (path.resolve(process.argv[1] || '') === fileURLToPath(import.meta.url)) {
  main().catch(error => { console.error(error.message); process.exitCode = 1; });
}
