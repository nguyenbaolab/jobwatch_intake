"""Layer: adapters.outbound.
Role: A chat model that checks the user's budget before a call and records the call after.
Depends on: application and domain.
"""

from __future__ import annotations

import json
from typing import Sequence

from jobwatch_intake.application.chat import ChatMessage, ChatModel, ChatReply, ToolSpec
from jobwatch_intake.application.usage import CostMeter
from jobwatch_intake.domain.usage import Prices


class MeteredChatModel:
    def __init__(self, model: ChatModel, meter: CostMeter, prices: Prices | None):
        self._model = model
        self.name = model.name
        self._meter = meter
        self._prices = prices

    def reply(self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec]) -> ChatReply:
        with self._meter.guard(self._prices):
            reply = self._model.reply(messages, tools)
            # Used only when the server reports no token counts.
            sent = sum(len(message.content) for message in messages)
            sent += sum(
                len(tool.description) + len(json.dumps(tool.input_schema)) for tool in tools
            )
            self._meter.record(
                "chat",
                self.name,
                self._prices,
                reply.prompt_tokens,
                reply.completion_tokens,
                sent,
                len(reply.text),
            )
        return reply
