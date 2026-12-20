'use client';

import Link from 'next/link';
import { DocumentSection, PublicDocument } from '@/components/public/PublicDocument';
import { PublicComplianceDetails } from '@/components/public/PublicComplianceDetails';
import { useLocale } from '@/contexts/LocaleContext';

export default function HelpPage() {
  const { locale } = useLocale();
  const zh = locale === 'zh-CN';
  const faqItems = [
    {
      question: zh ? '收不到邮箱验证码怎么办？' : 'What if the email code does not arrive?',
      answer: zh
        ? '先确认邮箱拼写并检查垃圾邮件；等待一分钟后再重发。如果页面提示邮件服务暂不可用，请记录发生时间，稍后重试或使用已发布的公开支持渠道。'
        : 'Confirm the address, check spam, and resend after one minute. If email delivery is temporarily unavailable, note the time, try again later, or use the published public support channel.',
    },
    {
      question: zh ? '为什么套餐页要求先选择站点？' : 'Why does the package page ask for a site?',
      answer: zh
        ? '服务中心用当前站点确认您对所属账号的权限。只有一个正常站点时会自动选择；多个站点时请先选择当前站点。'
        : 'The Portal uses the current site to verify access to its account. A sole active site is selected automatically; with multiple sites, choose the current site first.',
    },
    {
      question: zh ? 'QQ 登录后会接管 WordPress 吗？' : 'Does QQ login take over WordPress?',
      answer: zh
        ? '不会。QQ 仅用于 Cloud 服务中心身份认证；WordPress 内容、配置、最终确认与发布仍留在站点。'
        : 'No. QQ is only an identity method for the Cloud Portal. WordPress content, settings, final approval, and publishing remain in the site.',
    },
    {
      question: zh ? '可以把站点连接到另一个账户吗？' : 'Can I connect a site to another account?',
      answer: zh
        ? '可以。请先由原账户移除站点。原账户可随时重新连接；更换账户时，需要等待 Cloud 显示的冷却期结束，并通过已验证的 Addon 重新连接。是否可以连接以及具体时间，以 Cloud 页面显示为准，无需人工审核。套餐和额度不会转移。'
        : 'Yes. The previous account must remove the site first. That account may reconnect at any time. To use another account, wait until the cooldown shown by Cloud ends, then reconnect through a verified Addon. Cloud shows whether and when the site can be connected; no manual review is required. Plans and credits do not transfer.',
    },
  ];

  return (
    <PublicDocument
      updated={zh ? '更新日期：2026 年 12 月 20 日' : 'Updated: December 20, 2026'}
      eyebrow={zh ? '使用帮助' : 'Help'}
      title={zh ? '从这里开始' : 'Start here'}
      summary={zh ? '登录、连接 WordPress 站点，以及遇到异常时的最短路径。' : 'The shortest path for signing in, connecting WordPress, and handling service issues.'}
    >
      <DocumentSection title={zh ? '1. 登录服务中心' : '1. Sign in to the Portal'}>
        <p>{zh ? '使用邮箱验证码登录。首次使用请先注册，验证成功后即可获得 Free 服务和积分。若登录页显示 QQ 按钮，也可用 QQ 登录。' : 'Sign in with an email code. New here? Register and verify your account to get Free service and credits. You can also use QQ if the sign-in page shows that option.'}</p>
        <Link href="/portal/login" className="inline-flex font-bold text-[#2357ff] hover:underline">{zh ? '前往登录 →' : 'Go to sign in →'}</Link>
      </DocumentSection>
      <DocumentSection title={zh ? '2. 连接 WordPress' : '2. Connect WordPress'}>
        <p>{zh ? '确认站点可通过 HTTPS 访问，再以管理员身份登录 WordPress。' : 'Make sure your site uses HTTPS, then sign in to WordPress as an administrator.'}</p>
        <ol className="list-decimal space-y-2 pl-5">
          <li>
            {zh ? '在「插件 → 安装插件」中搜索并启用 ' : 'In Plugins → Add New Plugin, install and activate '}
            <a className="underline" href="https://wordpress.org/plugins/npcink-cloud-addon/">Npcink Cloud Addon</a>
            {zh ? '。' : '.'}
          </li>
          <li>{zh ? '打开「设置 → Npcink Cloud Addon」。若已安装 Toolbox，请从「Npcink AI → Cloud Addon」进入。' : 'Open Settings → Npcink Cloud Addon. With Toolbox active, use Npcink AI → Cloud Addon instead.'}</li>
          <li>{zh ? '在插件中添加当前站点，确认 Cloud 账号，返回 WordPress 查看连接状态。无需手工复制密钥。' : 'Add the current site from the plugin, confirm your Cloud account and check the connection back in WordPress. No need to copy keys.'}</li>
          <li>
            {zh ? '如需在区块编辑器中使用 AI，请安装并启用 WordPress 官方 ' : 'For the block editor, install and activate the official WordPress '}
            <a className="underline" href="https://wordpress.org/plugins/ai/">AI</a>
            {zh ? ' 插件，在「设置 → AI」中选择所需功能。' : ' plugin, then choose the features you need in Settings → AI.'}
          </li>
        </ol>
        <ul className="list-disc pl-5">
          <li>{zh ? 'Free 服务和额度属于所选账户，不属于站点；更换到其他账户时必须遵守 Cloud 显示的站点移除与冷却要求。' : 'Free service and credits belong to the selected account, not the site. Moving a site to another account must follow the removal and cooldown requirements shown by Cloud.'}</li>
        </ul>
      </DocumentSection>
      <DocumentSection title={zh ? '3. 检查服务状态' : '3. Check service status'}>
        <p>{zh ? '如果登录页或公开入口无法访问，先查看服务状态页。站点专属的运行记录和诊断只在登录后的服务中心展示。' : 'If the login or public entry is unavailable, check the service status page first. Site-specific runtime records and diagnostics appear only in the authenticated Portal.'}</p>
        <Link href="/status" className="inline-flex font-bold text-[#2357ff] hover:underline">{zh ? '查看服务状态 →' : 'View service status →'}</Link>
      </DocumentSection>
      <DocumentSection title={zh ? '4. 获取支持' : '4. Get support'}>
        <p>{zh ? '登录后从服务记录或支持入口提交问题，并附上站点名称、发生时间和可复现步骤。请勿提交密码、密钥或完整访问令牌。' : 'After signing in, submit a request from the service records or support area with the site name, time, and reproduction steps. Do not include passwords, keys, or full access tokens.'}</p>
        <Link href="/portal/support?new=1" className="inline-flex font-bold text-[#2357ff] hover:underline">{zh ? '提交工单 →' : 'Submit a ticket →'}</Link>
      </DocumentSection>
      <DocumentSection title={zh ? '常见问题' : 'Frequently asked questions'}>
        <div className="divide-y divide-slate-300 border-y border-slate-300 dark:divide-white/15 dark:border-white/15">
          {faqItems.map((item) => (
            <details key={item.question} className="group">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-6 py-4 font-bold text-slate-950 outline-none transition-colors hover:text-[#2357ff] focus-visible:text-[#2357ff] dark:text-white dark:hover:text-[#8ca7ff] dark:focus-visible:text-[#8ca7ff] [&::-webkit-details-marker]:hidden">
                <span>{item.question}</span>
                <span aria-hidden="true" className="shrink-0 text-xl font-normal text-slate-500 transition-transform group-open:rotate-180 dark:text-slate-400">
                  ⌄
                </span>
              </summary>
              <p className="max-w-3xl pb-5 pr-10 text-slate-600 dark:text-slate-300">{item.answer}</p>
            </details>
          ))}
        </div>
      </DocumentSection>
      <PublicComplianceDetails surface="help" />
    </PublicDocument>
  );
}
