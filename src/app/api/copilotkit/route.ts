import { CopilotRuntime, ExperimentalEmptyAdapter, copilotRuntimeNextJSAppRouterEndpoint } from "@copilotkit/runtime";
import { HttpAgent } from "@ag-ui/client";
import { NextRequest } from "next/server";
import { buildInvocationUrl, sigv4Fetch } from "@/src/lib/agent/agentcoreFetch";

/**
 * CopilotKit Runtime API Route
 *
 * HttpAgent（カスタム fetch で SigV4 署名）→ AgentCore。
 * agent と runtime はモジュールスコープで1回だけ生成。
 * forwardedProps（warmupMode など）は CopilotKit の properties からそのまま AgentCore へ渡る。
 */

const AGENTCORE_RUNTIME_ARN = process.env.NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN;

// モジュールスコープで agent と runtime を1回だけ生成
const agentUrl = AGENTCORE_RUNTIME_ARN ? buildInvocationUrl(AGENTCORE_RUNTIME_ARN) : "";

const agent = agentUrl
  ? new HttpAgent({ url: agentUrl, fetch: sigv4Fetch })
  : null;

// @ts-expect-error — @ag-ui/client HttpAgent と @copilotkit/runtime の型定義のバージョン差異
const runtime = agent ? new CopilotRuntime({ agents: { sample_agent: agent } }) : null;

export async function POST(req: NextRequest) {
  if (!runtime) {
    return new Response(
      JSON.stringify({ error: "NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN is not configured" }),
      { status: 500, headers: { "Content-Type": "application/json" } },
    );
  }

  // フロントエンドの Cognito トークン存在チェック
  const authHeader = req.headers.get("authorization") ?? "";
  if (!authHeader.startsWith("Bearer ")) {
    return new Response(
      JSON.stringify({ error: "Unauthorized" }),
      { status: 401, headers: { "Content-Type": "application/json" } },
    );
  }

  const { handleRequest } = copilotRuntimeNextJSAppRouterEndpoint({
    runtime,
    serviceAdapter: new ExperimentalEmptyAdapter(),
    endpoint: "/api/copilotkit",
  });

  return handleRequest(req);
}
