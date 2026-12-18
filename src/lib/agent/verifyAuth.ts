import { CognitoJwtVerifier } from "aws-jwt-verify";

/**
 * API Route 用の Cognito アクセストークン検証（サーバーサイド専用）。
 *
 * 署名（JWKS）、発行者（User Pool）、client_id、token_use=access、有効期限を検証する。
 * User Pool ID と client ID は、Amplify のビルドで生成される amplify_outputs.json から読む。
 * 設定が読めない場合は、検証できないので拒否する（fail closed）。
 */

type Verifier = { verify: (token: string) => Promise<{ sub: string }> };

let verifier: Verifier | null | undefined;

function getVerifier(): Verifier | null {
  if (verifier !== undefined) return verifier;
  try {
    const outputs = require("@/amplify_outputs.json");
    const auth = (outputs.default ?? outputs).auth as { user_pool_id?: string; user_pool_client_id?: string };
    if (!auth?.user_pool_id || !auth?.user_pool_client_id) {
      verifier = null;
    } else {
      verifier = CognitoJwtVerifier.create({
        userPoolId: auth.user_pool_id,
        clientId: auth.user_pool_client_id,
        tokenUse: "access",
      });
    }
  } catch {
    verifier = null;
  }
  return verifier;
}

export type AuthResult = { ok: true; sub: string } | { ok: false; status: number; error: string };

export async function verifyRequest(req: Request): Promise<AuthResult> {
  const header = req.headers.get("authorization") ?? "";
  const match = /^Bearer\s+(.+)$/.exec(header);
  if (!match) return { ok: false, status: 401, error: "Unauthorized" };
  const v = getVerifier();
  if (!v) return { ok: false, status: 500, error: "Auth is not configured" };
  try {
    const payload = await v.verify(match[1]);
    return { ok: true, sub: payload.sub };
  } catch {
    return { ok: false, status: 401, error: "Unauthorized" };
  }
}
