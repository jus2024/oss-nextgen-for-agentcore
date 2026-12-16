import os

from strands.models.bedrock import BedrockModel

# 既定は Sonnet 級。費用を抑える場合は MODEL_ID で Haiku 級へ切り替える。
DEFAULT_MODEL_ID = "global.anthropic.claude-sonnet-4-6"


def load_model() -> BedrockModel:
    """Get Bedrock model client using IAM credentials."""
    return BedrockModel(model_id=os.environ.get("MODEL_ID", DEFAULT_MODEL_ID))
