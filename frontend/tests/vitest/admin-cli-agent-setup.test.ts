import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { expect, test } from 'vitest';
import { getCliAgentSetup } from '@/features/admin/cli-tokens/agent-setup';

const cliFixture = `#!/bin/bash
set -u
[ -z "\${NPCINK_CLOUD_TOKEN:-}" ] || exit 40
case "$*" in
  'login --help'|'diagnostics feedback --help') exit 0;;
  'diagnostics runs --help') printf '%s\n' '  --issue-code CODE';;
  *) exit 41;;
esac
`;

test.each(['managed', 'PATH', 'installed', 'incompatible'])('setup checks the %s launcher without credentials', (kind) => {
  const home = mkdtempSync(join(tmpdir(), 'npcink-setup-'));
  try {
    const setup = getCliAgentSetup('http://127.0.0.1:1')!;
    const managed = join(home, '.local/share/npcink-cloud/bin/npcink');
    const pathCli = join(home, 'bin/npcink');
    const launcher = kind === 'PATH' ? pathCli : managed;
    function writeLauncher(path: string) {
      mkdirSync(dirname(path), { recursive: true });
      writeFileSync(path, cliFixture, { mode: 0o700 });
    }
    let prepare = setup.prepareCommand;
    if (kind === 'managed' || kind === 'PATH') writeLauncher(launcher);
    else {
      const installerFixture = join(home, 'installer');
      mkdirSync(dirname(managed), { recursive: true });
      writeFileSync(installerFixture, kind === 'installed' ? cliFixture : '#!/bin/bash\nexit 1\n', { mode: 0o700 });
      // Substitute only the verified installer block: run the same shell
      // selection and post-install checks without touching the network or Keychain.
      const block = `${setup.installCommand} >&2`.split('\n').map((line) => `  ${line}`).join('\n');
      expect(prepare).toContain(block);
      prepare = prepare.replace(block, '  /bin/cp "$HOME/installer" "$managed"');
    }
    const result = spawnSync('/bin/bash', [], {
      input: prepare,
      encoding: 'utf8',
      env: { HOME: home, PATH: `${dirname(pathCli)}:/usr/bin:/bin`, NPCINK_CLOUD_TOKEN: 'test-only' },
    });
    if (kind === 'incompatible') {
      expect(result.status).toBe(1);
      expect(result.stderr).toContain('does not support the required diagnostics commands');
      expect(result.stderr).not.toContain('unbound variable');
      expect(result.stdout).toBe('');
    } else {
      expect(result.status, result.stderr).toBe(0);
      expect(result.stdout.trim()).toBe(`Npcink CLI ready: ${launcher}`);
    }
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});
