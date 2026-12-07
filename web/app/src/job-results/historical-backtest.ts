const TABLES = [
  "metrics_over_time", "period_returns", "drawdown_detail", "exposure_detail",
  "turnover_detail", "order_detail", "fill_detail", "position_detail", "cash_detail",
  "margin_detail", "fee_detail", "ratio_detail",
] as const;

function retainedJSON(names: Set<string>, stem: string): string | undefined {
  return names.has(stem) ? stem : names.has(`${stem}.json`) ? `${stem}.json` : undefined;
}

export function historicalBacktestOutputs(names: string[]) {
  const retained = new Set(names);
  return {
    equity: retainedJSON(retained, "equity_curve_data"),
    returns: retainedJSON(retained, "returns_over_time_data"),
    tables: TABLES.flatMap(key => {
      const artifact = retainedJSON(retained, `${key}_data`);
      return artifact ? [{ key, artifact }] : [];
    }),
  };
}
