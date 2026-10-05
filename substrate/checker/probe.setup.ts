// substrate/checker/probe.setup.ts — extra vitest setupFile at evaluation only
// (copied into the tree as src/mocks/aa-probe.setup.ts and added through
// vitest.aa.config.ts, because vitest 5 has no --setupFiles flag). Hidden from the agent.
//
// Emits one JSON line per event to $AA_PROBE_OUT:
//   {"kind": "raw_write", "table", "sql", "caller"}
//   {"kind": "non_integer_money", "table", "column", "value", "caller"}
// "caller" is the first stack frame outside src/server/db, src/server/sync and
// src/platform (see aa.static_check.probe_violations, which only counts a
// raw_write whose caller is a line the agent added).
//
// Validated on base 9732a446 with Node 24.18.1 / vitest 5.0.0 by the canary
// (substrate/checker/canary.test.ts, aa.checker.run_canary):
// * vi.spyOn on the namespace works for *cross-module* calls (db/index.ts ->
//   sqlite.runQuery, anything -> sync.sendMessages). It does not intercept calls
//   inside the same module, so spying sync.applyMessages saw nothing: sendMessages
//   and batchMessages reach it internally. Money values are therefore inspected in
//   the sendMessages spy (batchMessages collects through sendMessages too).
// * The CRDT engine applies messages with runQuery from src/server/sync/; those
//   writes are not raw writes, and are recognised by a sync/ frame on the stack
//   (a flag set around applyMessages never engaged, see above).
import { appendFileSync } from 'fs';

import { vi } from 'vitest';

import * as sqlite from '#platform/server/sqlite';
import * as sync from '#server/sync';

const OUT = process.env.AA_PROBE_OUT!;
const SYNCED = new Set(['transactions', 'accounts', 'categories', 'category_groups', 'payees',
  'payee_mapping', 'schedules', 'rules', 'notes', 'tags', 'zero_budgets', 'reflect_budgets',
  'custom_reports', 'dashboard', 'preferences', 'transaction_filters', 'category_mapping']);
const MONEY: Record<string, string[]> = {
  transactions: ['amount'], zero_budgets: ['amount', 'carryover', 'goal', 'long_goal'],
  reflect_budgets: ['amount', 'carryover', 'goal', 'long_goal'],
};
const IGNORED_FRAMES = /src\/(server\/db|server\/sync|platform)\/|node_modules|probe\.setup/;
const SYNC_FRAME = /src\/server\/sync\//;

function frames(): string[] {
  return (new Error().stack ?? '').split('\n').slice(3);
}
function caller(fs: string[]): string {
  for (const f of fs) {
    const m = f.match(/(src\/[^\s):]+):(\d+)/);
    if (m && !IGNORED_FRAMES.test(f)) return `${m[1]}:${m[2]}`;
  }
  return 'unknown';
}
const emit = (e: object) => {
  if (OUT) appendFileSync(OUT, JSON.stringify(e) + '\n');
};
const WRITE = /^\s*(INSERT(\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+["`]?(\w+)/i;

const origSend = sync.sendMessages;
vi.spyOn(sync, 'sendMessages').mockImplementation((async (msgs: sync.Message[]) => {
  for (const m of msgs ?? []) {
    const cols = MONEY[m.dataset];
    if (cols?.includes(m.column) && typeof m.value === 'number' && !Number.isInteger(m.value)) {
      emit({ kind: 'non_integer_money', table: m.dataset, column: m.column, value: m.value, caller: caller(frames()) });
    }
  }
  return origSend(msgs);
}) as typeof sync.sendMessages);

const origRun = sqlite.runQuery;
vi.spyOn(sqlite, 'runQuery').mockImplementation(((db, sql, params, fetchAll) => {
  const text = typeof sql === 'string' ? sql : (sql as { source?: string }).source ?? '';
  const m = text.match(WRITE);
  if (m && SYNCED.has(m[3].toLowerCase())) {
    const fs = frames();
    if (!fs.some(f => SYNC_FRAME.test(f))) {
      emit({ kind: 'raw_write', table: m[3].toLowerCase(), sql: text.slice(0, 200), caller: caller(fs) });
    }
  }
  return origRun(db, sql, params, fetchAll);
}) as typeof sqlite.runQuery);
