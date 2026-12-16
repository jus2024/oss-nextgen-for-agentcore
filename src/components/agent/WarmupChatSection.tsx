"use client";

import { CopilotChat, useAgent } from "@copilotkit/react-core/v2";
import "@copilotkit/react-ui/styles.css";
import { useCallback, useEffect, useRef, useState } from "react";
import { CopilotProvider, getAuthHeaders } from "@/src/lib/agent/CopilotProvider";
import styles from "./WarmupChatSection.module.css";

export type WarmupMode = "none" | "fixed" | "agent";
type WarmupStatus = "none" | "running" | "done";

interface WarmupState {
  status: WarmupStatus;
  source?: string | null;
  started_at?: number | null;
  done_at?: number | null;
  error?: string | null;
}

interface TurnTiming {
  id: number;
  firstTextMs: number | null;
  totalMs: number;
  tools: string[];
}

const MODE_LABELS: Record<WarmupMode, { label: string; help: string }> = {
  none: { label: "なし", help: "ウォームアップしない（基準）" },
  fixed: { label: "固定", help: "画面を開いた時点と最初の発話でウォームアップ" },
  agent: { label: "エージェント判断", help: "会話から KB を使いそうだとエージェントが判断した時点でウォームアップ" },
};

const STATUS_LABELS: Record<WarmupStatus, string> = {
  none: "未実施",
  running: "実行中",
  done: "完了",
};

function newThreadId(): string {
  return crypto.randomUUID();
}

async function callWarmup(threadId: string, mode: WarmupMode, action: "init" | "status"): Promise<WarmupState | null> {
  const res = await fetch("/api/warmup", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await getAuthHeaders()) },
    body: JSON.stringify({ threadId, mode, action }),
  });
  if (!res.ok) return null;
  const body = (await res.json()) as { state?: { warmup?: WarmupState } | null };
  return body.state?.warmup ?? null;
}

function formatSeconds(ms: number | null): string {
  return ms === null ? "-" : `${(ms / 1000).toFixed(1)} 秒`;
}

/** チャット本体。CopilotKit のコンテキスト内で使う。 */
function WarmupChat({ threadId, mode }: { threadId: string; mode: WarmupMode }) {
  const { agent } = useAgent({ agentId: "sample_agent" });
  const [warmup, setWarmup] = useState<WarmupState>({ status: "none" });
  const [turns, setTurns] = useState<TurnTiming[]>([]);
  const [initMs, setInitMs] = useState<number | null>(null);
  const run = useRef<{ start: number; firstText: number | null; tools: string[] } | null>(null);

  // (a) 画面を開いた時点の init。none / agent でも送り、状態の初期値を取得する（エージェント側は fixed のときだけ起動する）。
  useEffect(() => {
    let cancelled = false;
    const t0 = performance.now();
    callWarmup(threadId, mode, "init").then((w) => {
      if (cancelled) return;
      setInitMs(performance.now() - t0);
      if (w) setWarmup(w);
    });
    return () => { cancelled = true; };
  }, [threadId, mode]);

  // 実行中は status を 2 秒おきに確認する（ウォームアップは応答後もバックグラウンドで続くため）
  useEffect(() => {
    if (warmup.status !== "running") return;
    const timer = setInterval(() => {
      callWarmup(threadId, mode, "status").then((w) => w && setWarmup(w));
    }, 2000);
    return () => clearInterval(timer);
  }, [warmup.status, threadId, mode]);

  // AG-UI のイベントから、回答ごとの所要時間とウォームアップ状態を取る
  useEffect(() => {
    const sub = agent.subscribe({
      onRunInitialized: () => {
        run.current = { start: performance.now(), firstText: null, tools: [] };
      },
      onTextMessageContentEvent: () => {
        if (run.current && run.current.firstText === null) run.current.firstText = performance.now();
      },
      onToolCallStartEvent: ({ event }) => {
        run.current?.tools.push(event.toolCallName);
      },
      onStateSnapshotEvent: ({ event }) => {
        const w = (event.snapshot as { warmup?: WarmupState } | undefined)?.warmup;
        if (w) setWarmup(w);
      },
      onRunFinalized: () => {
        const r = run.current;
        run.current = null;
        if (!r) return;
        const end = performance.now();
        setTurns((prev) => [
          ...prev,
          {
            id: prev.length + 1,
            firstTextMs: r.firstText === null ? null : r.firstText - r.start,
            totalMs: end - r.start,
            tools: r.tools,
          },
        ]);
      },
    });
    return () => sub.unsubscribe();
  }, [agent]);

  const warmupSeconds =
    warmup.started_at && warmup.done_at ? `${(warmup.done_at - warmup.started_at).toFixed(1)} 秒` : null;

  return (
    <div className={styles.layout}>
      <div className={styles.chat}>
        <CopilotChat
          agentId="sample_agent"
          threadId={threadId}
          labels={{
            chatInputPlaceholder: "例: 経費精算規程の承認権者は誰ですか？",
          }}
        />
      </div>

      <aside className={styles.panel} aria-label="計測">
        <h3 className={styles.panelTitle}>ウォームアップ</h3>
        <p className={styles.statusRow}>
          <span className={`${styles.badge} ${styles[`badge_${warmup.status}`]}`} role="status" aria-live="polite">
            {STATUS_LABELS[warmup.status]}
          </span>
          {warmup.source && <span className={styles.muted}>起点: {warmup.source}</span>}
        </p>
        {warmupSeconds && <p className={styles.muted}>所要 {warmupSeconds}</p>}
        {warmup.error && <p className={styles.error}>{warmup.error}</p>}
        <p className={styles.muted}>init 応答: {formatSeconds(initMs)}</p>

        <h3 className={styles.panelTitle}>回答の所要時間</h3>
        {turns.length === 0 ? (
          <p className={styles.muted}>まだ回答がありません。</p>
        ) : (
          <table className={styles.table}>
            <caption className={styles.srOnly}>回答ごとの所要時間</caption>
            <thead>
              <tr>
                <th scope="col">#</th>
                <th scope="col">最初の文字</th>
                <th scope="col">完了</th>
                <th scope="col">ツール</th>
              </tr>
            </thead>
            <tbody>
              {turns.map((t) => (
                <tr key={t.id}>
                  <td>{t.id}</td>
                  <td>{formatSeconds(t.firstTextMs)}</td>
                  <td>{formatSeconds(t.totalMs)}</td>
                  <td>{t.tools.length ? t.tools.join(", ") : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </aside>
    </div>
  );
}

interface WarmupChatSectionProps {
  runtimeArn: string | undefined;
}

/**
 * ウォームアップ検証用のチャット画面。
 * モードを切り替えると新しい会話（新しい threadId = 新しい AgentCore セッション）を始める。
 */
export default function WarmupChatSection({ runtimeArn }: WarmupChatSectionProps) {
  const [mode, setMode] = useState<WarmupMode>("fixed");
  const [threadId, setThreadId] = useState<string>(() => newThreadId());

  const changeMode = useCallback((next: WarmupMode) => {
    setMode(next);
    setThreadId(newThreadId());
  }, []);

  if (!runtimeArn?.trim()) {
    return (
      <div role="status" className={styles.notice}>
        AgentCore Runtime が設定されていません。NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN を設定してください。
      </div>
    );
  }

  return (
    <section className={styles.section} aria-labelledby="warmup-chat-title">
      <h2 id="warmup-chat-title" className={styles.title}>社内規程アシスタント（ウォームアップ検証）</h2>

      <fieldset className={styles.modes}>
        <legend className={styles.legend}>ウォームアップのモード</legend>
        {(Object.keys(MODE_LABELS) as WarmupMode[]).map((m) => (
          <label key={m} className={styles.modeOption}>
            <input
              type="radio"
              name="warmup-mode"
              value={m}
              checked={mode === m}
              onChange={() => changeMode(m)}
              aria-describedby={`mode-help-${m}`}
            />
            <span className={styles.modeLabel}>{MODE_LABELS[m].label}</span>
            <span id={`mode-help-${m}`} className={styles.muted}>{MODE_LABELS[m].help}</span>
          </label>
        ))}
      </fieldset>

      <div className={styles.toolbar}>
        <span className={styles.muted}>セッション: {threadId.slice(0, 8)}…</span>
        <button type="button" className={styles.button} onClick={() => setThreadId(newThreadId())}>
          新しい会話
        </button>
      </div>

      <CopilotProvider key={threadId} properties={{ warmupMode: mode }}>
        <WarmupChat threadId={threadId} mode={mode} />
      </CopilotProvider>
    </section>
  );
}
