import type { LedgerRow } from "./execution-ledger.ts";

export type LedgerPage<T = LedgerRow> = { rows: T[]; hasMore: boolean };
const BUFFERED_PAGES = 4;

async function* ledgerPages<T>(rows: AsyncIterable<T>, size: number): AsyncGenerator<LedgerPage<T>> {
  let page: T[] = [];
  for await (const row of rows) {
    if (page.length === size) {
      yield { rows: page, hasMore: true };
      page = [];
    }
    page.push(row);
  }
  yield { rows: page, hasMore: false };
}

/** Retain four pages and one lookahead row. Old pages can be revisited by replaying the stream. */
export class LedgerPager<T = LedgerRow> {
  private cursor: AsyncGenerator<LedgerPage<T>> | undefined;
  private recent = new Map<number, LedgerPage<T>>();
  private latest = 0;
  private closed = false;

  private readonly open: () => AsyncIterable<T>;
  private readonly size: number;

  constructor(open: () => AsyncIterable<T>, size = 25) {
    this.open = open;
    this.size = size;
  }

  async get(page: number): Promise<LedgerPage<T>> {
    if (this.closed) throw new Error("ledger_reader_closed");
    const cached = this.recent.get(page);
    if (cached) return cached;
    if (!this.cursor || page <= this.latest) {
      await this.cursor?.return(undefined);
      if (this.closed) throw new Error("ledger_reader_closed");
      this.cursor = ledgerPages(this.open(), this.size);
      this.latest = 0;
      this.recent.clear();
    }
    while (this.latest < page) {
      const next = await this.cursor.next();
      if (this.closed || next.done) throw new Error("ledger_page_unavailable");
      this.recent.set(++this.latest, next.value);
      this.recent.delete(this.latest - BUFFERED_PAGES);
    }
    return this.recent.get(page)!;
  }

  async close(): Promise<void> {
    this.closed = true;
    this.recent.clear();
    await this.cursor?.return(undefined);
  }
}
