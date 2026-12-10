export type TemporalRegisterRecord = Record<string, unknown>;
export function recordTimezone(record: TemporalRegisterRecord, fallback?: string): string | undefined;
export function formatTemporalValue(value: unknown, fieldName: string, record: TemporalRegisterRecord, inheritedTimezone?: string): string | null;
export function formatDetailLabel(key: string): string;
