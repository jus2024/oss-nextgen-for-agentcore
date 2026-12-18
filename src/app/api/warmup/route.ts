import { randomUUID } from "node:crypto";
import { NextRequest } from "next/server";
import { buildInvocationUrl, sigv4Fetch } from "@/src/lib/agent/agentcoreFetch";
import { verifyRequest } from "@/src/lib/agent/verifyAuth";

/**
 * ウォームアップ制御 API Route（init / status）
 *
 * 画面を開いた時点の init と、ウォームアップ状態の確認（status）を、チャットの run とは別に AgentCore へ送る。
 * エージェントは LLM を呼ばずに AG-UI の STATE_SNAPSHOT（warmup の状態）を返すので、その snapshot を JSON で返す。
 * 同じ threadId を runtimeSessionId に使うので、チャットと同じ microVM に届く。
 */

const AGENTCORE_RUNTIME_ARN = process.env.NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN;
const MODES = new Set(["none", "fixed", "agent"]);
const ACTIONS = new Set(["init", "status"]);

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export async function POST(req: NextRequest) {
  if (!AGENTCORE_RUNTIME_ARN) return json({ error: "NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN is not configured" }, 500);
  const auth = await verifyRequest(req);
  if (!auth.ok) return json({ error: auth.error }, auth.status);

  let input: { threadId?: unknown; mode?: unknown; action?: unknown };
  try {
    input = await req.json();
  } catch {
    return json({ error: "invalid JSON" }, 400);
  }
  const { threadId, mode, action } = input;
  if (typeof threadId !== "string" || !/^[A-Za-z0-9_-]{8,100}$/.test(threadId)) {
    return json({ error: "invalid threadId" }, 400);
  }
  if (typeof mode !== "string" || !MODES.has(mode)) return json({ error: "invalid mode" }, 400);
  if (typeof action !== "string" || !ACTIONS.has(action)) return json({ error: "invalid action" }, 400);

  const runInput = {
    threadId,
    runId: randomUUID(),
    state: {},
    tools: [],
    context: [],
    messages: [{ id: randomUUID(), role: "user", content: "__control__" }],
    forwardedProps: { warmupMode: mode, [action]: true },
  };

  const started = Date.now();
  const res = await sigv4Fetch(buildInvocationUrl(AGENTCORE_RUNTIME_ARN), { body: JSON.stringify(runInput) });
  if (!res.ok || !res.body) {
    return json({ error: `AgentCore responded ${res.status}`, detail: (await res.text()).slice(0, 300) }, 502);
  }

  let snapshot: unknown = null;
  for (const line of (await res.text()).split("\n")) {
    if (!line.startsWith("data:")) continue;
    try {
      const ev = JSON.parse(line.slice(5).trim()) as { type?: string; snapshot?: unknown };
      if (ev.type === "STATE_SNAPSHOT") snapshot = ev.snapshot;
    } catch {
      // SSE の不完全な行は無視する
    }
  }
  return json({ state: snapshot, elapsedMs: Date.now() - started });
}
