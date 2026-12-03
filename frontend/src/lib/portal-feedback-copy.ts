import type { Locale } from '@/lib/i18n';

// Portal-specific recovery and package copy; use the shared catalog for general labels.
export const portalFeedbackCopy = {
  en: {
    agencyDowngrade: 'Downgrade next period',
    notificationsOrigin: 'Open the Portal from the service address you normally use. For a preview, use the full entry link you were given instead of opening the local Portal directly.',
    emailChangeUnavailable: 'Email changes are unavailable right now. Your current sign-in methods are unchanged. Close this window and try again later.',
    exportCodeFailed: 'We could not send the verification code. Try again shortly.',
    exportUnavailable: 'Personal data export is unavailable right now. Check your account email and try again later.',
  },
  'zh-CN': {
    agencyDowngrade: '下期降档',
    notificationsOrigin: '请从你平时使用的服务地址打开门户。如果正在使用预览，请使用收到的完整入口链接，不要直接打开本地门户地址。',
    emailChangeUnavailable: '暂时无法修改邮箱，现有登录方式不受影响。请关闭此窗口，稍后再试。',
    exportCodeFailed: '未能发送验证码，请稍后重试。',
    exportUnavailable: '暂时无法导出本人数据。请确认账号邮箱有效，稍后再试。',
  },
} satisfies Record<Locale, Record<string, string>>;
