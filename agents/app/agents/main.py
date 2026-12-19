import os
import time

# Suppress OpenTelemetry warnings during local development; remove for production
if os.getenv("LOCAL_DEV") == "1":
    os.environ["OTEL_SDK_DISABLED"] = "true"

import uvicorn
from ag_ui_strands import StrandsAgentConfig, create_strands_app
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from kbsearch import events, warmup
from kbsearch.agui_agent import WarmupAgent, tools_for
from kbsearch.tools import search_kb, warm_up_kb
from model.load import load_model
from strands import Agent

SYSTEM_PROMPT = """あなたはサンプル商事株式会社の社内アシスタントです。
社内規程・手続・制度・申請に関する質問には、必ず search_kb で規程を検索し、その内容だけを根拠に日本語で簡潔に答えてください。
雑談には検索せずに答えてください。

【warm_up_kb が使える場合のみ】
warm_up_kb は、規程の検索を速くするための事前準備です（すぐに戻り、結果は答えに使いません）。
次の基準で、会話の中で社内規程を調べる流れになりそうだと判断した時点で、回答を書く前に 1 回だけ呼んでください。
- 呼ぶ: 社内の手続・申請・承認・休暇・経費・勤務ルール・セキュリティなどの話題が出た、またはそれを尋ねそうな前置きがあった（質問が確定する前でもよい）。
- 呼ばない: 天気、挨拶、近況、休憩の過ごし方など、社内ルールと無関係な雑談が続いている間。
- すでに呼んだ会話では、もう一度呼ばない。"""

# AgentCore の非同期タスク追跡（add_async_task / complete_async_task）と /ping の HealthyBusy 判定に使う。
# サーバーとしては使わず、FastAPI（ag-ui-strands）側に /ping を載せる。
core = BedrockAgentCoreApp()
warmup.init_service(core)

agent = Agent(
    model=load_model(),
    system_prompt=SYSTEM_PROMPT,
    tools=[search_kb, warm_up_kb],
)

config = StrandsAgentConfig(template_tools_provider=tools_for)

agui_agent = WarmupAgent(agent=agent, name="agents", description="社内規程アシスタント", config=config)
app = create_strands_app(agui_agent, path="/invocations", ping_path=None, cors_enabled=False)


_last_ping = {"status": None}


@app.get("/ping")
def ping():
    status = core.get_current_ping_status()
    if status.value != _last_ping["status"]:  # Healthy ⇔ HealthyBusy の遷移をログに残す（HealthyBusy の確認用）
        events.record("ping_status", status=status.value, tasks=core.get_async_task_info()["active_count"])
        _last_ping["status"] = status.value
    return {"status": status.value, "time_of_last_update": int(core._last_status_update_time or time.time())}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
