/**
 * Converts machine-readable PTL/IEC enum and section keys into display labels.
 * This formatter is presentation-only: never use its result in API payloads,
 * database comparisons, identifiers, authorization checks or route construction.
 */
const PTL_ACRONYMS: Readonly<Record<string, string>> = {
  aifmd: "AIFMD",
  aml: "AML",
  api: "API",
  aum: "AUM",
  cftc: "CFTC",
  esg: "ESG",
  fca: "FCA",
  gp: "GP",
  iec: "IEC",
  isin: "ISIN",
  i: "I",
  ii: "II",
  iii: "III",
  iv: "IV",
  v: "V",
  vi: "VI",
  vii: "VII",
  viii: "VIII",
  ix: "IX",
  x: "X",
  kyc: "KYC",
  kid: "KID",
  kiid: "KIID",
  lei: "LEI",
  llc: "LLC",
  llp: "LLP",
  lp: "LP",
  mifid: "MiFID",
  nav: "NAV",
  nfa: "NFA",
  ptl: "PTL",
  sec: "SEC",
  sicav: "SICAV",
  sif: "SIF",
  spv: "SPV",
  tvs: "TVS",
  ttl: "TTL",
  ucits: "UCITS",
  usd: "USD",
  eur: "EUR",
  gbp: "GBP",
};

export function formatPtlDisplayLabel(value: unknown, fallback = "Not available"): string {
  if (value === null || value === undefined) return fallback;

  const raw = String(value).trim();
  if (!raw) return fallback;

  const normalized = raw
    // Protect the mixed-case regulatory acronym before splitting camel case.
    .replace(/mifid/gi, " ptlmifidtoken ")
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLocaleLowerCase("en")
    .replace(/\bptlmifidtoken\b/g, "mifid");

  return normalized.replace(/\b[\p{L}\p{N}]+\b/gu, (token) => {
    if (Object.prototype.hasOwnProperty.call(PTL_ACRONYMS, token)) {
      return PTL_ACRONYMS[token];
    }
    return `${token.charAt(0).toLocaleUpperCase("en")}${token.slice(1)}`;
  });
}
