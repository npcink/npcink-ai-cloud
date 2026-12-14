'use client';

import { useState, useSyncExternalStore } from 'react';
import { useLocale } from '@/contexts/LocaleContext';
import { getCliAgentSetup } from './agent-setup';

const subscribe = () => () => {};
const readOrigin = () => window.location.origin;
const readServerOrigin = () => '';

export function CliAgentSetup() {
  const { t } = useLocale();
  const origin = useSyncExternalStore(subscribe, readOrigin, readServerOrigin);
  const setup = getCliAgentSetup(origin);
  const [copyState, setCopyState] = useState<'copied' | 'failed' | null>(null);
  const prompt = setup ? [
    t('admin.cli_tokens.agent_prompt_start', { origin: setup.origin }),
    t('admin.cli_tokens.agent_prompt_install'),
    `\`\`\`bash\n${setup.prepareCommand}\n\`\`\``,
    t('admin.cli_tokens.agent_prompt_verify'),
    `\`\`\`bash\n${setup.verifyCommand}\n\`\`\``,
    t('admin.cli_tokens.agent_prompt_login'),
    `\`\`\`bash\n${setup.loginCommand}\n\`\`\``,
    t('admin.cli_tokens.agent_prompt_summary'),
    `\`\`\`bash\n${setup.diagnosticsCommand}\n\`\`\``,
    `\`\`\`bash\n${setup.issueRunsCommand}\n\`\`\``,
  ].join('\n\n') : '';

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(prompt);
      setCopyState('copied');
    } catch {
      setCopyState('failed');
    }
  };

  return (
    <div data-ui="admin-cli-agent-setup" className="min-w-0 space-y-2 text-sm text-slate-700 dark:text-slate-300">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <button type="button" className="btn btn-primary whitespace-nowrap" disabled={!setup} onClick={() => void copy()}>
          {t('admin.cli_tokens.agent_copy')}
        </button>
        <span>{t('admin.cli_tokens.agent_setup_hint')}</span>
      </div>
      {origin && !setup ? <p role="status">{t('admin.cli_tokens.agent_insecure_origin')}</p> : null}
      {copyState === 'copied' ? <p role="status">{t('admin.cli_tokens.agent_copied')}</p> : null}
      {copyState === 'failed' ? (
        <label className="block">
          <span role="status">{t('admin.cli_tokens.agent_copy_failed')}</span>
          <textarea rows={5} readOnly value={prompt} onFocus={(event) => event.target.select()} className="mt-1 w-full rounded border border-slate-300 bg-white p-2 text-xs dark:border-slate-700 dark:bg-slate-900" />
        </label>
      ) : null}
      {setup ? (
        <details data-ui="admin-cli-install-guide" className="text-xs">
          <summary className="w-fit cursor-pointer font-medium">{t('admin.cli_tokens.install_title')}</summary>
          <div className="mt-2 space-y-2">
            <p>{t('admin.cli_tokens.install_manual_hint')}</p>
            <pre className="w-fit max-w-full overflow-x-auto rounded bg-slate-100 px-3 py-2 font-mono dark:bg-slate-800"><code>{setup.installCommand}</code></pre>
            <p>{t('admin.cli_tokens.install_manual_login')}</p>
            <pre className="w-fit max-w-full overflow-x-auto rounded bg-slate-100 px-3 py-2 font-mono dark:bg-slate-800"><code>{setup.loginCommand}</code></pre>
          </div>
        </details>
      ) : null}
    </div>
  );
}
