export type OptionalQuantity = number | null | undefined;

const integerFormat = new Intl.NumberFormat("vi-VN", {
  maximumFractionDigits: 0,
});

function normalizeInteger(value: OptionalQuantity): number | null {
  if (value === null || value === undefined) {
    return null;
  }

  if (!Number.isSafeInteger(value) || value < 0) {
    throw new RangeError("Giá trị cần là số nguyên không âm.");
  }

  // Intl.NumberFormat preserves the sign of -0, even for integer amounts.
  return value === 0 ? 0 : value;
}

function formatIntegerWithUnit(value: OptionalQuantity, unit: string): string {
  const normalized = normalizeInteger(value);
  return normalized === null ? "Chưa rõ" : `${integerFormat.format(normalized)} ${unit}`;
}

export function formatVnd(value: OptionalQuantity): string {
  return formatIntegerWithUnit(value, "đ");
}

export function formatGigabytes(value: OptionalQuantity): string {
  return formatIntegerWithUnit(value, "GB");
}

export function formatStorageGigabytes(value: OptionalQuantity): string {
  const normalized = normalizeInteger(value);
  if (normalized === null) {
    return "Chưa rõ";
  }

  if (normalized >= 1_024 && normalized % 1_024 === 0) {
    return `${integerFormat.format(normalized / 1_024)} TB`;
  }

  return `${integerFormat.format(normalized)} GB`;
}

export function formatGrams(value: OptionalQuantity): string {
  return formatIntegerWithUnit(value, "g");
}
