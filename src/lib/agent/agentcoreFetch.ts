import { Sha256 } from "@aws-crypto/sha256-js";
import { defaultProvider } from "@aws-sdk/credential-provider-node";
import { HttpRequest } from "@smithy/protocol-http";
import { SignatureV4 } from "@smithy/signature-v4";

/**
 * AgentCore Runtime への SigV4 署名つき fetch（サーバーサイド専用）。
 *
 * Amplify Hosting ではコンピューティングロールの認証情報で署名する。
 * AG-UI の threadId を runtimeSessionId（X-Amzn-Bedrock-AgentCore-Runtime-Session-Id）に使い、
 * 同じ会話のリクエストを同じ microVM に届ける（ウォームアップ状態をセッション内で共有するため）。
 */

export const REGION = "us-west-2";
const SESSION_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id";
// runtimeSessionId は 33 文字以上が必要
const MIN_SESSION_LENGTH = 33;

export function buildInvocationUrl(runtimeArn: string): string {
  const parts = runtimeArn.split(":");
  const region = parts[3] || REGION;
  const encodedArn = encodeURIComponent(runtimeArn);
  return `https://bedrock-agentcore.${region}.amazonaws.com/runtimes/${encodedArn}/invocations?qualifier=DEFAULT`;
}

/** threadId から runtimeSessionId を作る。短い場合は決定的に延長する。 */
export function toSessionId(threadId: string | undefined): string | undefined {
  if (!threadId) return undefined;
  const id = threadId.replace(/[^A-Za-z0-9_-]/g, "");
  if (!id) return undefined;
  return id.length >= MIN_SESSION_LENGTH ? id : `${id}-${"0".repeat(MIN_SESSION_LENGTH - id.length - 1)}`;
}

function threadIdOf(body: string): string | undefined {
  try {
    const parsed = JSON.parse(body) as { threadId?: unknown };
    return typeof parsed.threadId === "string" ? parsed.threadId : undefined;
  } catch {
    return undefined;
  }
}

export async function sigv4Fetch(url: string | URL | Request, init?: RequestInit): Promise<Response> {
  const targetUrl = new URL(typeof url === "string" ? url : url instanceof URL ? url.toString() : url.url);
  const body = init?.body ? String(init.body) : "";
  const sessionId = toSessionId(threadIdOf(body));

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
    host: targetUrl.hostname,
  };
  if (sessionId) headers[SESSION_HEADER] = sessionId;

  const httpRequest = new HttpRequest({
    method: "POST",
    protocol: targetUrl.protocol.replace(":", ""),
    hostname: targetUrl.hostname,
    path: targetUrl.pathname,
    query: Object.fromEntries(targetUrl.searchParams),
    headers,
    body,
  });

  const signer = new SignatureV4({
    service: "bedrock-agentcore",
    region: REGION,
    credentials: defaultProvider(),
    sha256: Sha256,
  });

  const signed = await signer.sign(httpRequest);

  return fetch(targetUrl.toString(), {
    method: "POST",
    headers: signed.headers as Record<string, string>,
    body,
    signal: init?.signal,
  });
}
