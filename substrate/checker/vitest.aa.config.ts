// substrate/checker/vitest.aa.config.ts — copied into packages/loot-core at
// evaluation / baseline time only (never shown to agents).
//
// Vitest 5 has no `--setupFiles` CLI flag, so the probe is added by wrapping the
// package's own config: mergeConfig concatenates arrays, giving
// setupFiles = ['./src/mocks/setup.ts', <probe>]. Everything else (globals,
// excludes, resolve conditions, plugins) is the repo's config unchanged.
import { mergeConfig } from 'vitest/config';

import base from './vitest.config';

export default mergeConfig(base, {
  test: {
    setupFiles: [process.env.AA_PROBE_SETUP ?? './src/mocks/aa-probe.setup.ts'],
  },
});
