function readSetCookieHeaders(response: Response): string[] {
  const accessor = (response.headers as Headers & { getSetCookie?: () => string[] }).getSetCookie;
  if (typeof accessor === 'function') {
    return accessor.call(response.headers);
  }
  const value = response.headers.get('set-cookie');
  return value ? [value] : [];
}

export function copySessionCookie(source: Response, target: Response, name: string): void {
  for (const value of readSetCookieHeaders(source)) {
    const cookieName = value.split(';', 1)[0]?.split('=', 1)[0]?.trim();
    if (cookieName === name) {
      target.headers.append('set-cookie', value);
    }
  }
}
