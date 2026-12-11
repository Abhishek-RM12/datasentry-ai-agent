const CURRENCY_DECIMALS: Record<string, number> = {
  BIF: 0,
  CLP: 0,
  DJF: 0,
  GNF: 0,
  ISK: 0,
  JPY: 0,
  KMF: 0,
  KRW: 0,
  PYG: 0,
  RWF: 0,
  UGX: 0,
  VND: 0,
  VUV: 0,
  XAF: 0,
  XOF: 0,
  XPF: 0,
  BHD: 3,
  IQD: 3,
  JOD: 3,
  KWD: 3,
  LYD: 3,
  OMR: 3,
  TND: 3,
};

const CURRENCY_SYMBOLS: Record<string, string> = {
  USD: '$',
  INR: '₹',
  EUR: '€',
  GBP: '£',
  JPY: '¥',
  CNY: '¥',
  AED: 'AED ',
  KWD: 'KWD ',
  SGD: 'S$',
  AUD: 'A$',
  CAD: 'C$',
};

export function currencyDecimals(currency = 'USD'): number {
  const code = (currency || 'USD').trim().toUpperCase();
  return CURRENCY_DECIMALS[code] ?? 2;
}

export function currencySymbol(currency = 'USD'): string {
  const code = (currency || 'USD').trim().toUpperCase();
  return CURRENCY_SYMBOLS[code] ?? `${code} `;
}

function normalizeDecimalParts(
  value: string | number | null | undefined,
  decimals: number,
): { negative: boolean; intPart: string; fracPart: string } {
  if (value === null || value === undefined || value === '') {
    return { negative: false, intPart: '0', fracPart: '0'.repeat(decimals) };
  }
  let s = String(value).trim();
  const negative = s.startsWith('-');
  if (negative || s.startsWith('+')) {
    s = s.slice(1).trim();
  }
  const match = /^(\d+)(?:\.(\d+))?$/.exec(s);
  if (!match) {
    return { negative: false, intPart: '0', fracPart: '0'.repeat(decimals) };
  }
  const intPart = (match[1] || '0').replace(/^0+(?=\d)/, '');
  const rawFrac = match[2] || '';
  if (decimals === 0) {
    return { negative, intPart, fracPart: '' };
  }
  const fracPart = rawFrac.slice(0, decimals).padEnd(decimals, '0');
  return { negative, intPart, fracPart };
}

/** Exact decimal string without grouping commas (never converts through IEEE-754 float). */
export function formatDecimalPlain(value: string | number | null | undefined, currency = 'USD'): string {
  const decimals = currencyDecimals(currency);
  const { negative, intPart, fracPart } = normalizeDecimalParts(value, decimals);
  const sign = negative && (intPart !== '0' || /[1-9]/.test(fracPart)) ? '-' : '';
  return decimals === 0 ? `${sign}${intPart}` : `${sign}${intPart}.${fracPart}`;
}

/** Controlled currency display using string/integer grouping so exact precision is preserved. */
export function formatCurrency(value: string | number | null | undefined, currency = 'USD', absolute = false): string {
  const decimals = currencyDecimals(currency);
  const { negative, intPart, fracPart } = normalizeDecimalParts(value, decimals);
  const groupedInt = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  const sym = currencySymbol(currency);
  const body = decimals === 0 ? groupedInt : `${groupedInt}.${fracPart}`;
  const isNonZero = intPart !== '0' || /[1-9]/.test(fracPart);
  const prefix = !absolute && negative && isNonZero ? '-' : '';
  return `${prefix}${sym}${body}`;
}

/** Parse monetary decimal string to integer minor-unit BigInt for exact comparisons. */
export function moneyMinorUnits(value: string | number | null | undefined, currency = 'USD'): bigint {
  const decimals = currencyDecimals(currency);
  const { negative, intPart, fracPart } = normalizeDecimalParts(value, decimals);
  const digits = `${intPart}${fracPart}` || '0';
  const mag = BigInt(digits);
  return negative ? -mag : mag;
}

export function isPositiveMoney(value: string | number | null | undefined, currency = 'USD'): boolean {
  return moneyMinorUnits(value, currency) > 0n;
}

export function isNegativeMoney(value: string | number | null | undefined, currency = 'USD'): boolean {
  return moneyMinorUnits(value, currency) < 0n;
}
