const number = (value: number) => value.toLocaleString('en-US');

function exactUnit(value: number, scale: number, unit: string) {
  const scaled = value / scale;
  return scaled >= 1 && scaled === Number(scaled.toFixed(2)) ? `${number(scaled)} ${unit}` : undefined;
}

export function formatLimitBytes(value: number, units: 'binary' | 'decimal' = 'binary') {
  return (units === 'decimal' ? exactUnit(value, 1_000_000, 'MB')
    : exactUnit(value, 2 ** 30, 'GiB') ?? exactUnit(value, 2 ** 20, 'MiB')) ?? `${number(value)} bytes`;
}

export function formatLimitLength(value: number) {
  return exactUnit(value, 1_000_000, 'Mb') ?? exactUnit(value, 1_000, 'kb') ?? `${number(value)} bp`;
}

export function formatLimitCount(value: number) {
  return exactUnit(value, 1_000_000, 'million') ?? number(value);
}
