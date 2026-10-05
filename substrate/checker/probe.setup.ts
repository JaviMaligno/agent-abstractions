// substrate/checker/probe.setup.ts — appended as an extra vitest setupFile at evaluation only
// (copied into the tree as src/mocks/aa-probe.setup.ts). Hidden from the agent.
//
// Emits one JSON line per event to $AA_PROBE_OUT:
//   {"kind": "raw_write", "table", "sql", "caller"}
//   {"kind": "non_integer_money", "table", "column", "value", "caller"}
// "caller" is the first stack frame outside src/server/db, src/server/sync and
// src/platform (see aa.static_check.probe_violations).
//
// NOT YET VALIDATED (plan Task 5, Step 2/4). If vi.spyOn cannot replace the ESM
// namespace exports in this vitest setup, switch to
// vi.mock('#platform/server/sqlite', async importOriginal => ...) with the same
// wrapping logic.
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

function caller(): string {
  const frames = (new Error().stack ?? '').split('\n').slice(2);
  for (const f of frames) {
    const m = f.match(/(src\/[^\s):]+):(\d+)/);
    if (m && !IGNORED_FRAMES.test(f)) return `${m[1]}:${m[2]}`;
  }
  return 'unknown';
}
const emit = (e: object) => {
  if (OUT) appendFileSync(OUT, JSON.stringify(e) + '\n');
};
const WRITE = /^\s*(INSERT(\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+["`]?(\w+)/i;

let applying = false;
const origApply = sync.applyMessages;
vi.spyOn(sync, 'applyMessages').mockImplementation(async (msgs, ...rest) => {
  for (const m of msgs) {
    const cols = MONEY[m.dataset];
    if (cols?.includes(m.column) && typeof m.value === 'number' && !Number.isInteger(m.value)) {
      emit({ kind: 'non_integer_money', table: m.dataset, column: m.column, value: m.value, caller: caller() });
    }
  }
  applying = true;
  try { return await origApply(msgs, ...rest); } finally { applying = false; }
});

const origRun = sqlite.runQuery;
vi.spyOn(sqlite, 'runQuery').mockImplementation(((db, sql, params, fetchAll) => {
  const text = typeof sql === 'string' ? sql : (sql as { source?: string }).source ?? '';
  const m = text.match(WRITE);
  if (m && !applying && SYNCED.has(m[3].toLowerCase())) {
    emit({ kind: 'raw_write', table: m[3].toLowerCase(), sql: text.slice(0, 200), caller: caller() });
  }
  return origRun(db, sql, params, fetchAll);
}) as typeof sqlite.runQuery);
