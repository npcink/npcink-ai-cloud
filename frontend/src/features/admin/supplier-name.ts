/** Display only: never translate the account ID used by settings and billing. */
export function supplierName(id: string, fallback: string, zh: boolean): string {
  if (zh && id === 'zhipu') return '智谱';
  if (zh && id === 'zhihu') return '知乎开放平台';
  return fallback;
}
