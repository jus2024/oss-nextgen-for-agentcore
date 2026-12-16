import os

# Suppress OpenTelemetry warnings during local development; remove for production
if os.getenv("LOCAL_DEV") == "1":
    os.environ["OTEL_SDK_DISABLED"] = "true"

import uvicorn
from strands import Agent
from ag_ui_strands import StrandsAgent, StrandsAgentConfig, create_strands_app
from model.load import load_model
from kbsearch.tools import search_kb, warm_up_kb

SYSTEM_PROMPT = """あなたはサンプル商事株式会社の社内アシスタントです。
社内規程・手続・制度・申請に関する質問には、必ず search_kb で規程を検索し、その内容だけを根拠に日本語で簡潔に答えてください。
雑談には検索せずに答えてください。"""

# ベースライン（none）計測では KB_ENABLE_WARMUP_TOOL=0 でウォームアップツールを外す（段階2で warmupMode ごとの切替に置換）
tools = [search_kb] if os.environ.get("KB_ENABLE_WARMUP_TOOL", "1") == "0" else [search_kb, warm_up_kb]

agent = Agent(
    model=load_model(),
    system_prompt=SYSTEM_PROMPT,
    tools=tools,
)

config = StrandsAgentConfig()

agui_agent = StrandsAgent(agent=agent, name="agents", description="社内規程アシスタント", config=config)
app = create_strands_app(agui_agent, path="/invocations", ping_path="/ping")

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
