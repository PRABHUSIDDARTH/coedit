import { Server } from "@hocuspocus/server";
import pg from "pg";
import { UpdateLog, type CompactionOptions } from "./update-log.ts";
import { SyncMetrics } from "./metrics.ts";
import { verifyTicket, type Role, type TicketClaims } from "./auth.ts";

export interface SyncOptions {
  port: number;
  /** Shared with the API, which mints the tickets this server verifies. */
  ticketSecret: string;
  databaseUrl: string;
  /** Milliseconds of quiet before a changed document is written to Postgres. */
  debounce?: number;
  stopOnSignals?: boolean;
  /** Largest single WebSocket message (a Yjs update, an initial sync, an awareness frame) in bytes.
   * Bigger frames make the `ws` library close the connection with 1009 before anything is parsed.
   * This bounds one update, not the total document. Default 8 MiB; the `ws` default is 100 MiB. */
  maxMessageBytes?: number;
  /** Connections (tabs) allowed on one document at a time; the next one is refused. 0 = no limit. */
  maxConnectionsPerDocument?: number;
  /** Look the user up in Postgres (membership of the file's workspace, file not soft-deleted) on every
   * connect and use that role instead of the one in the ticket. `optionsFromEnv` turns this on. */
  checkMembership?: boolean;
  /** With checkMembership: how often open connections are re-checked, in ms. A removed member or a
   * demoted editor is disconnected (and reconnects read-only or not at all). 0 = never. */
  revalidateMs?: number;
  /** When the update log is folded into a snapshot (default: see update-log.ts). */
  compaction?: CompactionOptions;
  /** Serve Prometheus metrics on this port (0 = a free port; undefined = off). Not behind the reverse proxy. */
  metricsPort?: number;
  /** Bearer token required on the metrics port; empty = none (the port is internal-network only). */
  metricsToken?: string;
}

export const DEFAULT_REVALIDATE_MS = 30_000;
/** (user, file) pairs checked per query in the periodic membership re-check. */
const REVALIDATE_CHUNK = 5000;
const ROLE_RANK = { viewer: 0, editor: 1, owner: 2 } as const;

export const DEFAULT_MAX_MESSAGE_BYTES = 8 * 1024 * 1024;
export const DEFAULT_MAX_CONNECTIONS_PER_DOCUMENT = 50;

/**
 * Hocuspocus server for docs and sheets. Document name = file id.
 * - Join: the client presents a short-lived ticket from the API; the API has already checked
 *   workspace membership, so this server holds no authorization logic beyond verifying it.
 * - Viewers connect read-only: Hocuspocus drops their updates before they reach the document.
 * - Persistence: `doc_updates` (appended changes) and `doc_states` (snapshot): see update-log.ts.
 */
export function createServer(options: SyncOptions): Server {
  const pool = new pg.Pool({ connectionString: options.databaseUrl, max: 5 });
  // Without a listener, an idle-connection error (e.g. Postgres restarting) would crash the process.
  pool.on("error", (err) => console.error("sync: postgres pool error", (err as { code?: string }).code ?? ""));

  const maxConnections = options.maxConnectionsPerDocument ?? DEFAULT_MAX_CONNECTIONS_PER_DOCUMENT;

  const checkMembership = options.checkMembership ?? false;

  /** The user's current role on the file's workspace, or null if not a member / file deleted. */
  async function currentRole(userId: string, fileId: string): Promise<Role | null> {
    const { rows } = await pool.query<{ role: Role }>(
      `select m.role::text as role from files f
         join memberships m on m.workspace_id = f.workspace_id and m.user_id = $2
        where f.id = $1 and f.deleted_at is null`,
      [fileId, userId],
    );
    return rows[0]?.role ?? null;
  }

  let timer: NodeJS.Timeout | undefined;
  let server: Server;
  const metrics = new SyncMetrics(pool, {
    counts: () => ({
      connections: server.hocuspocus.getConnectionsCount(),
      documents: server.hocuspocus.getDocumentsCount(),
    }),
  });

  server = new Server(
    {
      port: options.port,
      address: "0.0.0.0",
      quiet: true,
      debounce: options.debounce ?? 2000,
      maxDebounce: 10_000,
      stopOnSignals: options.stopOnSignals ?? true, // SIGTERM/SIGINT: flush documents, then exit

      // Runs before authentication, so it also bounds what an unauthenticated peer can hold open.
      async onConnect({ documentName, instance }) {
        const open = instance.documents.get(documentName)?.getConnectionsCount() ?? 0;
        if (maxConnections > 0 && open >= maxConnections) throw new Error("too many connections to this document");
      },

      async onAuthenticate({ token, documentName, connectionConfig }) {
        // A throw rejects the connection. The message never includes the token.
        let claims: TicketClaims;
        try {
          claims = verifyTicket(token, documentName, options.ticketSecret);
          if (checkMembership) {
            // The ticket was valid when minted (<= 60 s ago); the database is authoritative now.
            const role = await currentRole(claims.userId, documentName);
            if (role === null) throw new Error("no longer a member of this file");
            claims.role = role;
          }
        } catch (err) {
          metrics.authFailures.inc();
          throw err;
        }
        if (claims.role === "viewer") connectionConfig.readOnly = true;
        return { user: claims };
      },

      extensions: [new UpdateLog(pool, options.compaction, metrics.hooks)],

      async onDestroy() {
        clearInterval(timer);
        await metrics.close();
        await pool.end();
      },
    },
    { maxPayload: options.maxMessageBytes ?? DEFAULT_MAX_MESSAGE_BYTES },
  );

  /** Roles for many (user, file) pairs in one query per chunk. A pair that is absent from the result is
   * no longer a member (or the file is deleted). */
  async function currentRoles(pairs: { userId: string; fileId: string }[]): Promise<Map<string, Role>> {
    const roles = new Map<string, Role>();
    for (let i = 0; i < pairs.length; i += REVALIDATE_CHUNK) {
      const chunk = pairs.slice(i, i + REVALIDATE_CHUNK);
      const { rows } = await pool.query<{ user_id: string; file_id: string; role: Role }>(
        `select m.user_id::text as user_id, f.id::text as file_id, m.role::text as role
           from unnest($1::uuid[], $2::uuid[]) as p(user_id, file_id)
           join files f on f.id = p.file_id and f.deleted_at is null
           join memberships m on m.workspace_id = f.workspace_id and m.user_id = p.user_id`,
        [chunk.map((p) => p.userId), chunk.map((p) => p.fileId)],
      );
      for (const r of rows) roles.set(`${r.user_id}:${r.file_id}`, r.role);
    }
    return roles;
  }

  /** Close connections whose user was removed or demoted since they connected. One query per
   * REVALIDATE_CHUNK distinct (user, file) pairs, not one per open connection. */
  async function revalidate(): Promise<void> {
    const open = [...server.hocuspocus.documents.values()].flatMap((doc) =>
      [...doc.connections.values()].map(({ connection }) => ({ doc, connection })),
    );
    const known = open.flatMap(({ doc, connection }) => {
      const claims = (connection.context as { user?: TicketClaims } | undefined)?.user;
      return claims ? [{ doc, connection, claims }] : [];
    });
    const distinct = new Map<string, { userId: string; fileId: string }>();
    for (const { doc, claims } of known) distinct.set(`${claims.userId}:${doc.name}`, { userId: claims.userId, fileId: doc.name });
    let roles: Map<string, Role>;
    try {
      roles = await currentRoles([...distinct.values()]);
    } catch (err) {
      console.error("sync: membership re-check failed", (err as { code?: string }).code ?? "");
      return; // keep everyone connected; the next round tries again
    }
    for (const { doc, connection, claims } of known) {
      const role = roles.get(`${claims.userId}:${doc.name}`) ?? null;
      if (role === null || ROLE_RANK[role] < ROLE_RANK[claims.role]) {
        metrics.revalidationCloses.inc();
        connection.close({ code: 4403, reason: "Forbidden" });
      }
    }
  }

  const everyMs = options.revalidateMs ?? 0;
  if (checkMembership && everyMs > 0) {
    timer = setInterval(() => void revalidate(), everyMs);
    timer.unref();
  }
  if (options.metricsPort !== undefined) {
    const listen = server.listen.bind(server);
    server.listen = (async (...args: Parameters<Server["listen"]>) => {
      const result = await listen(...args);
      const port = await metrics.listen(options.metricsPort!, options.metricsToken);
      (server as Server & { metricsPort?: number }).metricsPort = port;
      return result;
    }) as Server["listen"];
  }
  return server;
}

function nonNegativeInt(raw: string | undefined, name: string, fallback: number): number {
  if (raw === undefined || raw === "") return fallback;
  const n = Number(raw);
  if (!Number.isInteger(n) || n < 0) throw new Error(`${name} must be a non-negative integer`);
  return n;
}

function positiveInt(raw: string | undefined, name: string, fallback: number): number {
  const n = nonNegativeInt(raw, name, fallback);
  if (n === 0) throw new Error(`${name} must be greater than 0`);
  return n;
}

export function optionsFromEnv(env: NodeJS.ProcessEnv = process.env): SyncOptions {
  const ticketSecret = env.WS_TICKET_SECRET ?? "";
  if (ticketSecret.length < 32) throw new Error("WS_TICKET_SECRET must be set (at least 32 characters)");
  if (!env.DATABASE_URL) throw new Error("DATABASE_URL must be set");
  return {
    port: Number(env.PORT ?? 1234),
    metricsPort: env.METRICS_PORT ? nonNegativeInt(env.METRICS_PORT, "METRICS_PORT", 0) : undefined,
    metricsToken: env.METRICS_TOKEN ?? "",
    ticketSecret,
    databaseUrl: env.DATABASE_URL,
    // Production path: always look the user up; MEMBERSHIP_CHECK=0 is only for debugging.
    checkMembership: env.MEMBERSHIP_CHECK !== "0",
    revalidateMs: nonNegativeInt(env.REVALIDATE_SECONDS, "REVALIDATE_SECONDS", DEFAULT_REVALIDATE_MS / 1000) * 1000,
    maxMessageBytes: positiveInt(env.MAX_MESSAGE_BYTES, "MAX_MESSAGE_BYTES", DEFAULT_MAX_MESSAGE_BYTES),
    maxConnectionsPerDocument: nonNegativeInt(
      env.MAX_CONNECTIONS_PER_DOC,
      "MAX_CONNECTIONS_PER_DOC",
      DEFAULT_MAX_CONNECTIONS_PER_DOCUMENT,
    ),
  };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const server = createServer(optionsFromEnv());
  await server.listen();
  console.log(`sync listening on :${server.configuration.port}`);
}
