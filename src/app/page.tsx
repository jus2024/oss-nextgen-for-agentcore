"use client";

import WarmupChatSection from "@/src/components/agent/WarmupChatSection";
import styles from "./page.module.css";

/** トップページ: OpenSearch Serverless NextGen のウォームアップ検証用チャット */
export default function Home() {
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <h1 className={styles.appTitle}>NextGen ウォームアップ検証</h1>
          <p className={styles.appSubtitle}>
            AgentCore Runtime × Bedrock Knowledge Bases × OpenSearch Serverless NextGen
          </p>
        </div>
      </header>
      <main className={styles.content}>
        <WarmupChatSection runtimeArn={process.env.NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN} />
      </main>
    </div>
  );
}
