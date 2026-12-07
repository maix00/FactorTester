export type OrderPriceLine = { from: number; to: number; price: number; side: "BUY" | "SELL" };

type CanvasTarget = { useMediaCoordinateSpace: (draw: (scope: {
  context: CanvasRenderingContext2D; mediaSize: { width: number; height: number };
}) => void) => void };

export class OrderPricePrimitive {
  private rows: OrderPriceLine[] = [];
  private scale: { priceRange: { minValue: number; maxValue: number } } | null = null;
  private requestUpdate: (() => void) | null = null;
  private readonly x: (time: number) => number | null;
  private readonly y: (price: number) => number | null;

  constructor(x: (time: number) => number | null, y: (price: number) => number | null) {
    this.x = x;
    this.y = y;
  }

  attached({ requestUpdate }: { requestUpdate: () => void }) {
    this.requestUpdate = requestUpdate;
  }

  detached() {
    this.requestUpdate = null;
  }

  setRows(rows: OrderPriceLine[]) {
    this.rows = rows;
    if (rows.length) {
      let minValue = rows[0].price, maxValue = rows[0].price;
      for (const row of rows) {
        minValue = Math.min(minValue, row.price);
        maxValue = Math.max(maxValue, row.price);
      }
      this.scale = { priceRange: { minValue, maxValue } };
    } else this.scale = null;
    this.requestUpdate?.();
  }

  autoscaleInfo() {
    return this.scale;
  }

  paneViews() {
    return [{ zOrder: () => "top", renderer: () => ({ draw: (target: CanvasTarget) => {
      target.useMediaCoordinateSpace(({ context, mediaSize }) => {
        context.save();
        context.setLineDash([4, 3]);
        context.lineWidth = 1.25;
        for (const side of ["BUY", "SELL"] as const) {
          context.strokeStyle = side === "BUY" ? "#078a73" : "#c14760";
          context.beginPath();
          for (const row of this.rows) {
            if (row.side !== side) continue;
            const from = this.x(row.from), to = this.x(row.to), y = this.y(row.price);
            if (from === null || to === null || y === null || to <= 0 || from >= mediaSize.width ||
                to <= from || y < 0 || y > mediaSize.height) continue;
            context.moveTo(Math.max(0, from), y);
            context.lineTo(Math.min(mediaSize.width, to), y);
          }
          context.stroke();
        }
        context.restore();
      });
    } }) }];
  }
}
