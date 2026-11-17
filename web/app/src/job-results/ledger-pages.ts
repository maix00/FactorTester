import type { LedgerRow } from "./execution-ledger.ts";

export type LedgerPage = { rows: LedgerRow[]; hasMore: boolean };
const PAGE_SIZE = 25;
const BUFFERED_PAGES = 4;

async function* ledgerPages(rows: AsyncIterable<LedgerRow>): AsyncGenerator<LedgerPage> {
  let page: LedgerRow[] = [];
  for await (const row of rows) {
    if (page.length === PAGE_SIZE) {
      yield { rows: page, hasMore: true };
      page = [];
    }
    page.push(row);
  }
  yield { rows: page, hasMore: false };
}

/** Retain four pages and one lookahead row. Old pages can be revisited by replaying the stream. */
export class LedgerPager {
  private cursor: AsyncGenerator<LedgerPage> | undefined;
  private recent = new Map<number, LedgerPage>();
  private latest = 0;
  private closed = false;

  private readonly open: () => AsyncIterable<LedgerRow>;

  constructor(open: () => AsyncIterable<LedgerRow>) {
    this.open = open;
  }

  async get(page: number): Promise<LedgerPage> {
    if (this.closed) throw new Error("ledger_reader_closed");
    const cached = this.recent.get(page);
    if (cached) return cached;
    if (!this.cursor || page <= this.latest) {
      await this.cursor?.return(undefined);
      if (this.closed) throw new Error("ledger_reader_closed");
      this.cursor = ledgerPages(this.open());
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
