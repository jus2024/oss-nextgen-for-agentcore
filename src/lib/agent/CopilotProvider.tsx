"use client";

import { CopilotKit } from "@copilotkit/react-core/v2";
import { fetchAuthSession } from "aws-amplify/auth";
import { useState, useEffect, type ReactNode } from "react";

interface CopilotProviderProps {
  children: ReactNode;
  /** AG-UI の forwardedProps としてエージェントに渡す値（例: warmupMode） */
  properties?: Record<string, unknown>;
}

/** Cognito のアクセストークンを Bearer ヘッダーとして返す（未設定なら空）。 */
export async function getAuthHeaders(): Promise<Record<string, string>> {
  try {
    const session = await fetchAuthSession();
    const token = session.tokens?.accessToken?.toString();
    return token ? { Authorization: `Bearer ${token}` } : {};
  } catch {
    return {};
  }
}

/**
 * CopilotKit を Next.js API Route 経由で AgentCore Runtime に接続するプロバイダー。
 *
 * /api/copilotkit が CopilotKit Runtime として動作し、AgentCore Runtime にプロキシする。
 * 認証は Amplify の Cognito トークンを Bearer ヘッダーとして渡す。
 */
export function CopilotProvider({ children, properties }: CopilotProviderProps) {
  const [headers, setHeaders] = useState<Record<string, string> | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAuthHeaders().then((h) => {
      if (!cancelled) setHeaders(h);
    });
    return () => { cancelled = true; };
  }, []);

  if (headers === null) {
    return (
      <div style={{ padding: "1rem", color: "#6b7280", fontSize: "0.9rem" }}>
        認証情報を取得中...
      </div>
    );
  }

  return (
    <CopilotKit
      runtimeUrl="/api/copilotkit"
      headers={headers}
      properties={properties}
      agent="sample_agent"
      enableInspector={false}
      showDevConsole={false}
    >
      {children}
    </CopilotKit>
  );
}
