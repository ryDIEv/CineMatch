"""Агент CineMatch: промпт, инструменты и один повтор — ADR-026, 027, 045, 048."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import ModelMessage
from pydantic_ai.settings import ModelSettings

from cinematch.agents.llm import LlmModels
from cinematch.agents.prompt_loader import PromptLibrary
from cinematch.agents.tools import ToolRegistry
from cinematch.agents.trace import context_summary
from cinematch.data.schemas import PreferenceProfile
from cinematch.overall.contracts import (
    AgentOutput,
    AgentTrace,
    EveningContext,
    SessionState,
)
from cinematch.overall.errors import ErrorCode, ServiceError, ToolError

from .checks import checked
from .prompt import merge_context
from .prompt_parts import PromptPartsMixin
from .result import (
    SCHEMA_REASON,
    AgentTurn,
    InvalidOutput,
    empty_output,
    safe_progress,
)
from .turn_state import TurnHints


class CineMatchAgent(PromptPartsMixin):
    """Агент CineMatch: промпт из файла, инструменты реестра, один повтор."""

    def __init__(self, models: LlmModels, prompts: PromptLibrary, data: Any) -> None:
        self.models = models
        self.prompts = prompts
        self.data = data

    # --- extract_context --------------------------------------------------

    async def extract(self, message: str) -> EveningContext:
        """Контекст вечера из сообщения — отдельный вызов модели (ADR-026).

        Промпт `extract_context.md` (125 §5), модель `LLM_CLASSIFIER_MODEL`,
        температура 0 (125 §1; ADR-040). Невалидный ответ — один повтор, затем
        `INVALID_PARAM`: его получает модель как результат инструмента, ход
        продолжается без нового контекста.
        """
        system = self.prompts.render("extract_context.md", genres=", ".join(self.data.get_genres()))
        # Повтор делает код, а не Pydantic AI: он должен быть ровно один.
        extractor: Agent[None, EveningContext] = Agent(
            output_type=EveningContext,
            system_prompt=system,
            retries={"output": 0},
            name="extract-context",
        )
        last_error: UnexpectedModelBehavior | None = None
        for _attempt in range(2):
            try:
                result = await extractor.run(message, model=self.models.classifier)
            except UnexpectedModelBehavior as error:
                last_error = error
                continue
            return result.output
        raise ToolError(
            ErrorCode.INVALID_PARAM,
            "extract_context: не удалось разобрать контекст вечера",
        ) from last_error

    def extract_tool(self, registry: ToolRegistry) -> Callable[..., Any]:
        """Инструмент `extract_context` для модели, привязанный к реестру хода."""

        async def extract_context(message: str) -> dict[str, Any]:
            """Извлечь контекст вечера из сообщения.

            Настроение, энергия, свободное время, компания, пожелания и запреты
            по жанрам, важные детали. Возвращает только то, что человек сказал
            в этом сообщении; накопленный контекст сливается кодом.
            """
            registry.notify("extract_context")
            args = (message,)
            cached = registry.cached_result("extract_context", args)
            if cached is not None:
                # Повтор того же сообщения не вызывает модель и не пишет шаг
                # трассы: результат уже разобран в этом ходе (120 §2.1).
                return {
                    **cached,
                    "note": (
                        "Уже разбирали это сообщение, результат тот же. "
                        "Повторно не вызывай extract_context — переходи к find_movies."
                    ),
                }
            try:
                update = await self.extract(message)
            except ToolError as error:
                return error.to_result()
            # Контекст обновляется до find_movies: настроение и профиль
            # превращаются в запреты жанров уже в этом ходе (ADR-051).
            registry.context = merge_context(registry.context, update)
            registry.note_turn_context(update)
            registry.record(
                AgentTrace(
                    step="Контекст",
                    action="extract_context()",
                    summary=context_summary(update),
                )
            )
            result = registry.context.model_dump(exclude_none=True)
            registry.remember_result("extract_context", args, result)
            return result

        return extract_context

    # --- Ход --------------------------------------------------------------

    def build(
        self,
        *,
        registry: ToolRegistry,
        state: SessionState,
        profile: PreferenceProfile | None,
        today: str | None = None,
        city: str | None = None,
        hints: TurnHints | None = None,
    ) -> Agent[ToolRegistry, AgentOutput]:
        """Собрать агента хода: промпт, инструменты и тип ответа."""
        parts = self.prompt_parts(
            state=state,
            profile=profile,
            today=today,
            city=city,
            hints=hints or TurnHints(),
        )

        return Agent(
            output_type=AgentOutput,
            # Промпт идёт `instructions`, а не `system_prompt`: история сессии
            # хранится без системных частей (contracts §2.5), и со второго хода
            # Pydantic AI не подставлял бы `system_prompt`, считая, что история
            # несёт его сама. `instructions` пересылаются на каждом запросе,
            # поэтому правила, профиль и контекст действуют в каждом ходе.
            instructions=parts,
            # Порядок — 130 §4: extract_context первым, затем инструменты данных.
            tools=[self.extract_tool(registry), *registry.tools()],
            deps_type=ToolRegistry,
            retries={"output": 0},
            name="cinematch",
        )

    async def run(
        self,
        *,
        user_id: str,
        message: str,
        state: SessionState,
        profile: PreferenceProfile | None = None,
        history: list[ModelMessage] | None = None,
        today: str | None = None,
        city: str | None = None,
        hints: TurnHints | None = None,
        on_progress: Callable[[str, str], None] | None = None,
    ) -> AgentTurn:
        """Провести один ход диалога и вернуть ответ, трассу и контекст."""
        registry, agent = self._prepare_turn(
            user_id=user_id,
            state=state,
            profile=profile,
            on_progress=on_progress,
            today=today,
            city=city,
            hints=hints,
        )

        output, messages, reason = await self._first_attempt(agent, registry, message, history)
        # `check` — после ответа модели и до сборки ответа (146 §6, п. 7; 110 §4).
        registry.notify_check()

        if reason is None:
            output, reason = checked(registry, output)

        if reason is not None:
            output, messages = await self._retry_turn(agent, registry, message, messages, reason)

        return AgentTurn(
            output=output,
            movies=registry.found_cards(),
            trace=list(registry.trace),
            context=registry.context,
            pending=registry.pending,
            messages=messages,
            tool_calls=registry.tool_calls,
        )

    def _prepare_turn(
        self,
        *,
        user_id: str,
        state: SessionState,
        profile: PreferenceProfile | None,
        on_progress: Callable[[str, str], None] | None,
        today: str | None,
        city: str | None,
        hints: TurnHints | None = None,
    ) -> tuple[ToolRegistry, Agent[ToolRegistry, AgentOutput]]:
        """Реестр инструментов и агент одного хода."""
        registry = ToolRegistry(
            self.data,
            user_id=user_id,
            state=state,
            profile=profile,
            on_progress=safe_progress(on_progress),
        )
        agent = self.build(
            registry=registry,
            state=state,
            profile=profile,
            today=today,
            city=city,
            hints=hints,
        )
        return registry, agent

    async def _retry_turn(
        self,
        agent: Agent[ToolRegistry, AgentOutput],
        registry: ToolRegistry,
        message: str,
        messages: list[ModelMessage],
        reason: str,
    ) -> tuple[AgentOutput, list[ModelMessage]]:
        """Один повтор после проверки; невалидный повтор — `LLM_INVALID_OUTPUT`."""
        output, messages = await self._retry(agent, registry, message, messages, reason)
        registry.notify_check()
        output, remaining = checked(registry, output)
        if remaining is not None:
            raise ServiceError(ErrorCode.LLM_INVALID_OUTPUT)
        return output, messages

    async def _first_attempt(
        self,
        agent: Agent[ToolRegistry, AgentOutput],
        registry: ToolRegistry,
        message: str,
        history: list[ModelMessage] | None,
    ) -> tuple[AgentOutput, list[ModelMessage], str | None]:
        """Первый запрос; невалидная схема — причина повтора, а не ошибка.

        Невалидный ответ не показывается: вместо него ставится заглушка, а
        `reason` заставляет `run` сделать ровно один повтор (120 §5).
        """
        try:
            output, messages = await self._ask(agent, registry, message, history)
        except InvalidOutput as error:
            return empty_output(), error.messages, SCHEMA_REASON
        return output, messages, None

    async def _retry(
        self,
        agent: Agent[ToolRegistry, AgentOutput],
        registry: ToolRegistry,
        message: str,
        history: list[ModelMessage],
        reason: str,
    ) -> tuple[AgentOutput, list[ModelMessage]]:
        """Второй запрос после невалидного ответа — `retry_invalid_output.md`."""
        instructions = self.prompts.render("retry_invalid_output.md", error=reason)
        try:
            # Инструменты уже вызваны в первом запросе: повтор исправляет только
            # ответ по готовым результатам. Иначе модель повторяет поиск и
            # упирается в лимит 8 вызовов (`LIMIT_EXCEEDED`, NFR-AG-10).
            # Температура повтора — 0 (125 §1): исправление должно быть
            # детерминированным, а не новой вариацией того же ответа.
            with agent.override(tools=[], model_settings=ModelSettings(temperature=0)):
                return await self._ask(agent, registry, message, history, instructions=instructions)
        except InvalidOutput as error:
            raise ServiceError(ErrorCode.LLM_INVALID_OUTPUT) from error

    async def _ask(
        self,
        agent: Agent[ToolRegistry, AgentOutput],
        registry: ToolRegistry,
        message: str,
        history: list[ModelMessage] | None,
        *,
        instructions: str | None = None,
    ) -> tuple[AgentOutput, list[ModelMessage]]:
        """Один запрос к агенту с вызовом инструментов; ответ — `AgentOutput`."""
        run: Any = None
        try:
            async with agent.iter(
                message,
                model=self.models.agent,
                deps=registry,
                message_history=history,
                instructions=instructions,
            ) as run:
                async for _node in run:
                    pass
                assert run.result is not None
                return run.result.output, run.all_messages()
        except UnexpectedModelBehavior as error:
            messages = list(run.all_messages()) if run is not None else []
            raise InvalidOutput("ответ не соответствует схеме AgentOutput", messages) from error
