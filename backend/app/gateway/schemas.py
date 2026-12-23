from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class FunctionDefinition(BaseModel):
    name: str
    description: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    strict: bool | None = None


class ChatTool(BaseModel):
    type: Literal["function"] = "function"
    function: FunctionDefinition


class FunctionCall(BaseModel):
    name: str
    arguments: str


class ToolCall(BaseModel):
    id: str
    type: Literal["function"] = "function"
    function: FunctionCall


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: Literal[
        "system",
        "developer",
        "user",
        "assistant",
        "tool",
    ]

    content: str | list[dict[str, Any]] | None = None

    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[ToolCall] | None = None


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    model: str = "auto"

    messages: list[ChatMessage] = Field(
        min_length=1,
    )

    temperature: float | None = Field(
        default=0.7,
        ge=0,
        le=2,
    )

    top_p: float | None = Field(
        default=1.0,
        gt=0,
        le=1,
    )

    max_tokens: int | None = Field(
        default=None,
        gt=0,
    )

    max_completion_tokens: int | None = Field(
        default=None,
        gt=0,
    )

    stream: bool = False

    tools: list[ChatTool] | None = None

    tool_choice: Any = None

    parallel_tool_calls: bool | None = None

    response_format: dict[str, Any] | None = None

    stop: str | list[str] | None = None

    frequency_penalty: float | None = Field(
        default=None,
        ge=-2,
        le=2,
    )

    presence_penalty: float | None = Field(
        default=None,
        ge=-2,
        le=2,
    )

    seed: int | None = None

    user: str | None = None


class ChatCompletionResponse(BaseModel):
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list[dict[str, Any]]
    usage: dict[str, Any] | None = None


class ChatCompletionChunk(BaseModel):
    id: str
    object: str = "chat.completion.chunk"
    created: int
    model: str
    choices: list[dict[str, Any]]