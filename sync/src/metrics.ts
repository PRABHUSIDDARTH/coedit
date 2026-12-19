import http from "node:http";
import { timingSafeEqual } from "node:crypto";
import type pg from "pg";
import client from "prom-client";

/** What UpdateLog reports. Kept as an interface so tests and the log do not need prom-client. */
export interface LogHooks {
  flush(seconds: number, ok: boolean): void;
  compaction(): void;
}

export interface MetricsSource {
  /** Open WebSocket connections (tabs) and loaded documents, read at scrape time. */
  counts(): { connections: number; documents: number };
}

/**
 * Prometheus metrics for the sync server, on their own port so they are never reachable through
 * the public reverse proxy (which forwards only /sync). Labels are fixed strings: no document
 * id, user id or token is ever a label.
 */
export class SyncMetrics {
  readonly registry = new client.Registry();
  readonly authFailures: client.Counter;
  readonly revalidationCloses: client.Counter;
  private readonly flushSeconds: client.Histogram<"outcome">;
  private readonly compactions: client.Counter;
  private httpServer?: http.Server;

  constructor(pool: pg.Pool, source: MetricsSource) {
    const registry = this.registry;
    new client.Gauge({
      name: "coedit_sync_connections",
      help: "Open WebSocket connections.",
      registers: [registry],
      collect() {
        this.set(source.counts().connections);
      },
    });
    new client.Gauge({
      name: "coedit_sync_documents",
      help: "Documents loaded in memory.",
      registers: [registry],
      collect() {
        this.set(source.counts().documents);
      },
    });
    for (const [name, help, read] of [
      ["total", "Postgres connections open from the sync server.", () => pool.totalCount],
      ["idle", "Idle Postgres connections.", () => pool.idleCount],
      ["waiting", "Queries waiting for a free Postgres connection.", () => pool.waitingCount],
    ] as const) {
      new client.Gauge({
        name: `coedit_sync_db_pool_${name}`,
        help,
        registers: [registry],
        collect() {
          this.set(read());
        },
      });
    }
    this.flushSeconds = new client.Histogram({
      name: "coedit_sync_flush_duration_seconds",
      help: "Time to write a document's pending changes to Postgres.",
      labelNames: ["outcome"],
      buckets: [0.002, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5],
      registers: [registry],
    });
    this.compactions = new client.Counter({
      name: "coedit_sync_compactions_total",
      help: "Times the update log was folded into a snapshot.",
      registers: [registry],
    });
    this.authFailures = new client.Counter({
      name: "coedit_sync_auth_failures_total",
      help: "Connections refused at authentication.",
      registers: [registry],
    });
    this.revalidationCloses = new client.Counter({
      name: "coedit_sync_revalidation_closes_total",
      help: "Connections closed because the user was removed or demoted.",
      registers: [registry],
    });
    client.collectDefaultMetrics({ register: registry, prefix: "coedit_sync_" });
  }

  readonly hooks: LogHooks = {
    flush: (seconds, ok) => this.flushSeconds.observe({ outcome: ok ? "ok" : "error" }, seconds),
    compaction: () => this.compactions.inc(),
  };

  /** Serve GET /metrics on `port` (0 = pick a free one). `token`, when set, is required as a bearer token. */
  listen(port: number, token = ""): Promise<number> {
    this.httpServer = http.createServer(async (req, res) => {
      if (req.method !== "GET" || req.url !== "/metrics") {
        res.writeHead(404).end();
        return;
      }
      if (token) {
        const given = Buffer.from(req.headers.authorization ?? "");
        const want = Buffer.from(`Bearer ${token}`);
        if (given.length !== want.length || !timingSafeEqual(given, want)) {
          res.writeHead(401, { "WWW-Authenticate": "Bearer" }).end();
          return;
        }
      }
      res.writeHead(200, { "Content-Type": this.registry.contentType });
      res.end(await this.registry.metrics());
    });
    return new Promise((resolve, reject) => {
      this.httpServer!.once("error", reject);
      this.httpServer!.listen(port, "0.0.0.0", () => resolve((this.httpServer!.address() as { port: number }).port));
    });
  }

  close(): Promise<void> {
    return new Promise((resolve) => (this.httpServer ? this.httpServer.close(() => resolve()) : resolve()));
  }
}
