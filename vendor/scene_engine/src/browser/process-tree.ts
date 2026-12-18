/**
 * Owned-process-tree utilities for browser lifecycle hardening (Phase 7D).
 *
 * Purpose: identify — by exact PID, never by broad process name — the
 * processes spawned by THIS invocation (Playwright driver → browser →
 * renderer children) so an emergency shutdown can terminate only what we
 * own. argv-array spawn, shell:false, no PATH-dependent targets that would
 * match unrelated processes.
 *
 * Descendants are resolved via the OS process table:
 *  - Windows: powershell Get-CimInstance Win32_Process (pid/ppid/cmdline)
 *  - POSIX:   ps -eo pid=,ppid=,args=
 *
 * This is a diagnostic/emergency path — normal cleanup goes through
 * browser.close(); nothing here runs on the happy path.
 */

import { spawn } from "node:child_process";

export interface ProcessEntry {
  pid: number;
  ppid: number;
  cmd: string;
}

function runCommand(exe: string, argv: string[], timeoutMs = 15000): Promise<string> {
  return new Promise((resolve, reject) => {
    const child = spawn(exe, argv, { shell: false, windowsHide: true });
    let out = "";
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      reject(new Error(`${exe} timed out`));
    }, timeoutMs);
    child.stdout.on("data", (d: Buffer) => {
      out += d.toString("utf8");
      if (out.length > 8 * 1024 * 1024) out = out.slice(0, 8 * 1024 * 1024);
    });
    child.on("error", (e) => { clearTimeout(timer); reject(e); });
    child.on("close", () => { clearTimeout(timer); resolve(out); });
  });
}

/** Full process table as pid/ppid/cmd entries. */
export async function processTable(): Promise<ProcessEntry[]> {
  if (process.platform === "win32") {
    const out = await runCommand("powershell.exe", [
      "-NoProfile", "-NonInteractive", "-Command",
      "Get-CimInstance Win32_Process | ForEach-Object { " +
        "$p=$_.ProcessId; $pp=$_.ParentProcessId; " +
        "$c=($_.CommandLine -replace '[\\r\\n\\t]+',' '); " +
        "Write-Output (\"$p`t$pp`t$c\") }",
    ]);
    const rows: ProcessEntry[] = [];
    for (const line of out.split(/\r?\n/)) {
      const t = line.indexOf("\t");
      const t2 = t < 0 ? -1 : line.indexOf("\t", t + 1);
      if (t < 0 || t2 < 0) continue;
      const pid = Number(line.slice(0, t));
      const ppid = Number(line.slice(t + 1, t2));
      if (Number.isInteger(pid) && Number.isInteger(ppid)) {
        rows.push({ pid, ppid, cmd: line.slice(t2 + 1) });
      }
    }
    return rows;
  }
  const out = await runCommand("ps", ["-eo", "pid=,ppid=,args="]);
  const rows: ProcessEntry[] = [];
  for (const line of out.split(/\r?\n/)) {
    const m = /^\s*(\d+)\s+(\d+)\s+(.*)$/.exec(line);
    if (m) rows.push({ pid: Number(m[1]), ppid: Number(m[2]), cmd: m[3] ?? "" });
  }
  return rows;
}

/** All descendants (children, grandchildren, ...) of `rootPid`. */
export function descendantsOf(rootPid: number, table: ProcessEntry[]): ProcessEntry[] {
  const byParent = new Map<number, ProcessEntry[]>();
  for (const e of table) {
    const list = byParent.get(e.ppid) ?? [];
    list.push(e);
    byParent.set(e.ppid, list);
  }
  const out: ProcessEntry[] = [];
  const queue = [rootPid];
  const seen = new Set<number>([rootPid]);
  while (queue.length) {
    const cur = queue.pop()!;
    for (const e of byParent.get(cur) ?? []) {
      if (seen.has(e.pid)) continue;
      seen.add(e.pid);
      out.push(e);
      queue.push(e.pid);
    }
  }
  return out;
}

/** Descendants of this process matching the Playwright-owned markers. */
export async function playwrightDescendants(
  rootPid = process.pid,
): Promise<ProcessEntry[]> {
  const table = await processTable();
  const desc = descendantsOf(rootPid, table);
  return desc.filter((e) =>
    /ms-playwright|headless_shell|playwright[^ ]*driver|driver\.js/i.test(e.cmd),
  );
}

/**
 * Force-terminate a specific owned process tree. `pid` must come from
 * descendant enumeration of THIS process — never a name match.
 */
export async function killProcessTree(pid: number): Promise<void> {
  if (process.platform === "win32") {
    // /T terminates the tree rooted at the exact owned PID.
    await runCommand("taskkill.exe", ["/PID", String(pid), "/T", "/F"]).catch(() => undefined);
    return;
  }
  const table = await processTable().catch(() => [] as ProcessEntry[]);
  const tree = descendantsOf(pid, table);
  // Bottom-up: children first, then the root.
  const byDepth = new Map<number, number>();
  const depth = (p: number): number => {
    const memo = byDepth.get(p);
    if (memo !== undefined) return memo;
    const parent = table.find((e) => e.pid === p)?.ppid;
    const d = parent !== undefined && tree.some((e) => e.pid === parent) ? depth(parent) + 1 : 0;
    byDepth.set(p, d);
    return d;
  };
  for (const e of [...tree].sort((a, b) => depth(b.pid) - depth(a.pid))) {
    try { process.kill(e.pid, "SIGKILL"); } catch { /* already gone */ }
  }
  try { process.kill(pid, "SIGKILL"); } catch { /* already gone */ }
}
