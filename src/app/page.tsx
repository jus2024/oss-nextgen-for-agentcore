"use client";

import WarmupChatSection from "@/src/components/agent/WarmupChatSection";
import styles from "./page.module.css";

/** トップページ: OpenSearch Serverless NextGen のウォームアップ検証用チャット */
export default function Home() {
  return (
    <main className={styles.main}>
      <section className={styles.hero}>
        <h1 className={styles.title}>NextGen ウォームアップ検証</h1>
        <p className={styles.subtitle}>
          AgentCore Runtime × Bedrock Knowledge Bases × OpenSearch Serverless NextGen
        </p>
      </section>

      <WarmupChatSection runtimeArn={process.env.NEXT_PUBLIC_AGENTCORE_RUNTIME_ARN} />
    </main>
  );
}
