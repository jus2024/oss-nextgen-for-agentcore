"use client";

import { CopilotChat, useAgent } from "@copilotkit/react-core/v2";
import "@copilotkit/react-core/v2/styles.css";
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

const MODES: { value: WarmupMode; label: string; help: string }[] = [
  { value: "none", label: "なし", help: "ウォームアップしません（基準）。OCU が 0 なら、最初の検索で 10〜30 秒待ちます。" },
  { value: "fixed", label: "固定", help: "画面を開いた時点と最初の発話で、ダミー検索を先に投げます。" },
  { value: "agent", label: "エージェント判断", help: "社内規程の話題になりそうだとエージェントが判断した時点で、自分でダミー検索を投げます。" },
];

const STATUS_LABELS: Record<WarmupStatus, string> = { none: "未実施", running: "実行中", done: "完了" };
const SOURCE_LABELS: Record<string, string> = {
  init: "画面表示時",
  first_utterance: "最初の発話",
  agent: "エージェントの判断",
};
const SCALE_MS = 30_000; // 所要時間バーの目盛り（30 秒）

const CHAT_LABELS = {
  chatInputPlaceholder: "例: 経費精算規程の承認権者は誰ですか？",
  chatDisclaimerText: "回答は合成した社内規程（検証用）にもとづきます。",
  welcomeMessageText: "社内規程について質問してください。雑談から始めても構いません。",
  modalHeaderTitle: "社内規程アシスタント",
  chatInputToolbarAddButtonLabel: "添付",
  chatInputToolbarToolsButtonLabel: "ツール",
  assistantMessageToolbarCopyMessageLabel: "コピー",
  assistantMessageToolbarCopyCodeLabel: "コードをコピー",
  assistantMessageToolbarCopyCodeCopiedLabel: "コピーしました",
  assistantMessageToolbarThumbsUpLabel: "良い回答",
  assistantMessageToolbarThumbsDownLabel: "良くない回答",
  assistantMessageToolbarReadAloudLabel: "読み上げ",
  assistantMessageToolbarRegenerateLabel: "再生成",
  userMessageToolbarCopyMessageLabel: "コピー",
  userMessageToolbarEditMessageLabel: "編集",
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

function sec(ms: number | null): string {
  return ms === null ? "-" : `${(ms / 1000).toFixed(1)} 秒`;
}

/** 1 秒ごとに再描画するための現在時刻 */
function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(t);
  }, [active]);
  return now;
}

function WarmupCard({ warmup, initMs }: { warmup: WarmupState; initMs: number | null }) {
  const now = useNow(warmup.status === "running");
  const elapsedMs =
    warmup.started_at == null
      ? null
      : ((warmup.done_at ?? now / 1000) - warmup.started_at) * 1000;

  return (
    <section className={styles.card} aria-labelledby="warmup-card-title">
      <h2 id="warmup-card-title" className={styles.cardTitle}>ウォームアップ</h2>
      <div className={styles.statusLine}>
        <span className={`${styles.badge} ${styles[`badge_${warmup.status}`]}`} role="status" aria-live="polite">
          {warmup.status === "running" && <span className={styles.spinner} aria-hidden="true" />}
          {STATUS_LABELS[warmup.status]}
        </span>
        {elapsedMs !== null && (
          <span className={styles.elapsed}>
            {warmup.status === "running" ? "経過 " : "所要 "}
            {sec(elapsedMs)}
          </span>
        )}
      </div>
      <dl className={styles.facts}>
        <div>
          <dt>起点</dt>
          <dd>{warmup.source ? (SOURCE_LABELS[warmup.source] ?? warmup.source) : "-"}</dd>
        </div>
        <div>
          <dt>init 応答</dt>
          <dd>{sec(initMs)}</dd>
        </div>
      </dl>
      {warmup.error && <p className={styles.error}>{warmup.error}</p>}
    </section>
  );
}

function TimingsCard({ turns }: { turns: TurnTiming[] }) {
  return (
    <section className={styles.card} aria-labelledby="timings-card-title">
      <h2 id="timings-card-title" className={styles.cardTitle}>回答の所要時間</h2>
      {turns.length === 0 ? (
        <p className={styles.muted}>まだ回答がありません。</p>
      ) : (
        <ol className={styles.turns}>
          {[...turns].reverse().map((t) => {
            const usedKb = t.tools.includes("search_kb");
            return (
              <li key={t.id} className={styles.turn}>
                <div className={styles.turnHead}>
                  <span className={styles.turnNo}>#{t.id}</span>
                  <span className={styles.turnTotal}>{sec(t.totalMs)}</span>
                  <span className={styles.turnFirst}>最初の文字 {sec(t.firstTextMs)}</span>
                </div>
                <div
                  className={styles.bar}
                  role="img"
                  aria-label={`完了まで ${sec(t.totalMs)}`}
                >
                  <span
                    className={`${styles.barFill} ${usedKb ? styles.barKb : ""}`}
                    style={{ width: `${Math.min(100, (t.totalMs / SCALE_MS) * 100)}%` }}
                  />
                </div>
                {t.tools.length > 0 && (
                  <ul className={styles.tools} aria-label="使ったツール">
                    {t.tools.map((name, i) => (
                      <li key={`${name}-${i}`} className={styles.tool}>{name}</li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ol>
      )}
      <p className={styles.scaleNote}>バーの全幅は 30 秒。色付きは KB 検索あり。</p>
    </section>
  );
}

/** チャット本体と計測パネル。CopilotKit のコンテキスト内で使う。 */
function WarmupChat({ threadId, mode }: { threadId: string; mode: WarmupMode }) {
  const { agent } = useAgent({ agentId: "sample_agent" });
  const [warmup, setWarmup] = useState<WarmupState>({ status: "none" });
  const [turns, setTurns] = useState<TurnTiming[]>([]);
  const [initMs, setInitMs] = useState<number | null>(null);
  const run = useRef<{ start: number; started: boolean; firstText: number | null; tools: string[] } | null>(null);

  // 画面を開いた時点の init（エージェント側は fixed のときだけウォームアップを起動する）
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
        run.current = { start: performance.now(), started: false, firstText: null, tools: [] };
      },
      onRunStartedEvent: () => {
        if (run.current) run.current.started = true;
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
        // ページ表示時の connect（AgentCore には送られない）は RUN_STARTED が来ないので記録しない
        if (!r || !r.started) return;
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

  return (
    <div className={styles.body}>
      <div className={styles.chat}>
        <CopilotChat agentId="sample_agent" threadId={threadId} labels={CHAT_LABELS} />
      </div>
      <aside className={styles.panel} aria-label="計測">
        <WarmupCard warmup={warmup} initMs={initMs} />
        <TimingsCard turns={turns} />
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

  const current = MODES.find((m) => m.value === mode)!;

  return (
    <div className={styles.app}>
      <div className={styles.controls}>
        <fieldset className={styles.modeGroup}>
          <legend className={styles.modeLegend}>ウォームアップのモード</legend>
          <div className={styles.segmented}>
            {MODES.map((m) => (
              <label key={m.value} className={styles.segment}>
                <input
                  type="radio"
                  name="warmup-mode"
                  value={m.value}
                  checked={mode === m.value}
                  onChange={() => changeMode(m.value)}
                  className={styles.segmentInput}
                />
                <span className={styles.segmentLabel}>{m.label}</span>
              </label>
            ))}
          </div>
          <p className={styles.modeHelp} aria-live="polite">{current.help}</p>
        </fieldset>

        <div className={styles.session}>
          <span className={styles.muted}>
            セッション <code className={styles.code}>{threadId.slice(0, 8)}</code>
          </span>
          <button type="button" className={styles.button} onClick={() => setThreadId(newThreadId())}>
            新しい会話
          </button>
        </div>
      </div>

      <CopilotProvider key={threadId} properties={{ warmupMode: mode }}>
        <WarmupChat threadId={threadId} mode={mode} />
      </CopilotProvider>
    </div>
  );
}
