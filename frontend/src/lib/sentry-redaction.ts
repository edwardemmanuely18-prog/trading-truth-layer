const SENSITIVE_KEY = /(?:token|authorization|cookie|secret|password|api[_-]?key|credential)/i;
const IEAN_PATH_TOKEN = /(\/external\/iean\/)(?!invitation(?:\/|$)|session(?:\/|$)|sessions(?:\/|$)|submit(?:\/|$)|redeem(?:\/|[?#]|$))[^/?#\s]+/gi;
const SENSITIVE_PARAMETER = /((?:^|[?&#\s;,])(?:invitation_?token|session_?token|access_?token|refresh_?token|token|authorization|api_?key)=)[^&#\s;,}]*/gi;
const SENSITIVE_JSON_VALUE = /(["']?(?:invitation_?token|session_?token|access_?token|refresh_?token|token|authorization|api_?key|cookie)["']?\s*:\s*)(?:"[^"]*"|'[^']*')/gi;
const IEAN_COOKIE_VALUE = /(\bttl_iean_session=)[^;,\s]+/gi;
const BEARER_VALUE = /\bBearer\s+[A-Za-z0-9._~+/-]{16,}={0,2}/gi;

export function redactSensitiveText(value: string): string {
  return String(value)
    .replace(IEAN_PATH_TOKEN, "$1[REDACTED]")
    .replace(SENSITIVE_PARAMETER, "$1[REDACTED]")
    .replace(SENSITIVE_JSON_VALUE, '$1"[REDACTED]"')
    .replace(IEAN_COOKIE_VALUE, "$1[REDACTED]")
    .replace(BEARER_VALUE, "Bearer [REDACTED]");
}

function redactValue(value: unknown, key?: string): unknown {
  if (key && SENSITIVE_KEY.test(key)) return "[REDACTED]";
  if (typeof value === "string") return redactSensitiveText(value);
  if (Array.isArray(value)) return value.map((item) => redactValue(item));
  if (value && typeof value === "object") {
    const output: Record<string, unknown> = {};
    for (const [itemKey, itemValue] of Object.entries(value)) {
      output[itemKey] = redactValue(itemValue, itemKey);
    }
    return output;
  }
  return value;
}

export function redactSentryEvent<T>(event: T): T {
  return redactValue(event) as T;
}

export function redactSentryBreadcrumb<T>(breadcrumb: T): T {
  return redactValue(breadcrumb) as T;
}
