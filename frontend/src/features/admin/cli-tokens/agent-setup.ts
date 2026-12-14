import manifest from './macos-installer.json';

const MANAGED_CLI = '"$HOME/.local/share/npcink-cloud/bin/npcink"';

function shellQuote(value: string) {
  return `'${value.replaceAll("'", "'\\''")}'`;
}

export function getCliAgentSetup(origin: string) {
  if (!origin) return null;
  const url = new URL(origin);
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback)) return null;

  const originArg = shellQuote(url.origin);
  const endpoint = `${url.origin}${manifest.path}`;
  const installCommand = [
    '(',
    '  set -eu',
    '  installer=$(/usr/bin/mktemp)',
    '  trap \'/bin/rm -f -- "$installer"\' EXIT',
    `  /usr/bin/curl --disable -fsS --proto '=${url.protocol.slice(0, -1)}' --max-time 60 ${shellQuote(endpoint)} -o "$installer"`,
    `  printf '%s  %s\\n' '${manifest.sha256}' "$installer" | /usr/bin/shasum -a 256 -c -`,
    '  /usr/bin/env -u BASH_ENV /bin/bash "$installer"',
    ')',
  ].join('\n');
  const prepareCommand = [
    "/usr/bin/env -u BASH_ENV /bin/bash <<'NPCINK_SETUP'",
    'set -eu',
    `managed=${MANAGED_CLI}`,
    'supports_diagnostics() {',
    '  local help',
    '  [ -x "$1" ] &&',
    '    /usr/bin/env -u NPCINK_CLOUD_TOKEN "$1" login --help >/dev/null 2>&1 &&',
    '    help=$(/usr/bin/env -u NPCINK_CLOUD_TOKEN "$1" diagnostics runs --help 2>/dev/null) &&',
    '    /usr/bin/env -u NPCINK_CLOUD_TOKEN "$1" diagnostics feedback --help >/dev/null 2>&1 &&',
    `    printf '%s\\n' "$help" | /usr/bin/grep -Eq -- '(^|[[:space:]])--issue-code([[:space:],=]|$)'`,
    '}',
    'if supports_diagnostics "$managed"; then',
    '  cli="$managed"',
    'elif [ ! -e "$managed" ] && [ ! -L "$managed" ] &&',
    '  path_cli=$(type -P npcink) && supports_diagnostics "$path_cli"; then',
    '  cli="$path_cli"',
    'else',
    ...`${installCommand} >&2`.split('\n').map((line) => `  ${line}`),
    '  cli="$managed"',
    '  if ! supports_diagnostics "$cli"; then',
    `    printf '%s\\n' 'Npcink CLI does not support the required diagnostics commands after installation.' >&2`,
    '    exit 1',
    '  fi',
    'fi',
    `printf 'Npcink CLI ready: %s\\n' "$cli"`,
    'NPCINK_SETUP',
  ].join('\n');
  return {
    installCommand,
    prepareCommand,
    origin: url.origin,
    verifyCommand: `env -u NPCINK_CLOUD_TOKEN ${MANAGED_CLI} overview --base-url ${originArg}`,
    loginCommand: `env -u NPCINK_CLOUD_TOKEN ${MANAGED_CLI} login --base-url ${originArg}`,
    diagnosticsCommand: `env -u NPCINK_CLOUD_TOKEN ${MANAGED_CLI} diagnostics runtime --recent-minutes 1440 --base-url ${originArg}`,
    issueRunsCommand: `env -u NPCINK_CLOUD_TOKEN ${MANAGED_CLI} diagnostics runs --issue-code 'ISSUE_CODE' --recent-minutes 1440 --base-url ${originArg}`,
  };
}
