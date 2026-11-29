// Состояние чата: загрузка, ход работы, лента, ошибки — ui/110, ui/146 §1.
//
// Диалог целиком ведёт агент: интерфейс отправляет текст (или `movie_id`
// карточкой) и показывает ответ (ADR-024, NFR-UI-13). Фразы хода работы
// приходят событиями `progress`, тексты ответов и ошибок — с сервера.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiClient } from "../api/client";
import { NetworkError, ServiceError } from "../api/errors";
import type { AgentResponse, RecommendedMovie } from "../api/types";
import { TEXTS } from "../texts";

/** Состояния экрана чата — ui/110 «Состояния экранов». */
export type ChatStatus = "loading" | "ready" | "busy" | "unavailable";

export interface UserEntry {
  id: number;
  kind: "user";
  text: string;
}

export interface AgentEntry {
  id: number;
  kind: "agent";
  response: AgentResponse;
  /** Выбранная карточка этой подборки; остальные после выбора неактивны. */
  chosenMovieId: number | null;
}

export interface SystemEntry {
  id: number;
  kind: "system";
  text: string;
  tone: "error" | "notice";
}

export type FeedEntry = UserEntry | AgentEntry | SystemEntry;

/** Новая запись ленты: `id` выдаёт `useChat`. */
type NewEntry =
  | { kind: "user"; text: string }
  | { kind: "system"; text: string; tone: "error" | "notice" };

export interface ChatState {
  entries: FeedEntry[];
  status: ChatStatus;
  /** Текущая фраза хода работы — `progress.text`, contracts §3. */
  progress: string | null;
  /** Город из `GET /session` — строка города в шапке. */
  city: string | null;
  /** Согласие из `GET /session` — подпись на экране «Мои данные». */
  consentGiven: boolean;
  /** Идентификатор последней карточки согласия: только её кнопки активны. */
  activeConsentId: number | null;
  /** Идентификатор последней подборки: только её карточки выбираются. */
  activeTicketsId: number | null;
  send: (text: string) => void;
  pick: (entryId: number, movie: RecommendedMovie) => void;
  acceptConsent: (accepted: boolean) => void;
  applyCity: (city: string) => void;
  reset: (notice?: string) => void;
}

/** Текст для экрана `unavailable` — ui/110. */
const UNAVAILABLE = TEXTS.unavailable;

/** Текст ошибки без тела ответа: своего текста интерфейс не придумывает. */
function errorText(error: unknown): string {
  if (error instanceof ServiceError) return error.message || UNAVAILABLE;
  if (error instanceof NetworkError) return UNAVAILABLE;
  return UNAVAILABLE;
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

export function useChat(api: ApiClient): ChatState {
  const [entries, setEntries] = useState<FeedEntry[]>([]);
  const [status, setStatus] = useState<ChatStatus>("loading");
  const [progress, setProgress] = useState<string | null>(null);
  const [city, setCity] = useState<string | null>(null);
  const [consentGiven, setConsentGiven] = useState(false);
  const nextId = useRef(1);
  const inFlight = useRef<AbortController | null>(null);
  /** Открытие сессии: один промис на всё время жизни приложения. */
  const boot = useRef<Promise<void> | null>(null);

  const add = useCallback((entry: NewEntry): number => {
    const id = nextId.current++;
    setEntries((current) => [...current, { ...entry, id } as FeedEntry]);
    return id;
  }, []);

  const addAgent = useCallback(
    (response: AgentResponse) => {
      const id = nextId.current++;
      setEntries((current) => [
        ...current,
        { id, kind: "agent", response, chosenMovieId: null },
      ]);
      return id;
    },
    [],
  );

  const addError = useCallback((error: unknown) => {
    const id = nextId.current++;
    setEntries((current) => [
      ...current,
      { id, kind: "system", text: errorText(error), tone: "error" },
    ]);
  }, []);

  /** Открытие приложения: `GET /session`, затем `/start` (ui/130). */
  const load = useCallback(
    async (notice?: string) => {
      setStatus("loading");
      setProgress(null);
      setEntries(
        notice
          ? [{ id: nextId.current++, kind: "system", text: notice, tone: "notice" }]
          : [],
      );

      const controller = new AbortController();
      inFlight.current?.abort();
      inFlight.current = controller;

      try {
        const info = await api.session();
        setCity(info.city);
        setConsentGiven(info.consent);
        const response = await api.sendMessage(TEXTS.startCommand, null, {
          onProgress: (event) => setProgress(event.text),
          signal: controller.signal,
        });
        addAgent(response);
        setStatus("ready");
      } catch (error) {
        if (isAbort(error)) return;
        addError(error);
        setStatus("unavailable");
      } finally {
        setProgress(null);
      }
    },
    [addAgent, addError, api],
  );

  useEffect(() => {
    // Открытие ровно один раз: StrictMode монтирует компонент дважды, но
    // второй `/start` получил бы `409 SESSION_BUSY` (ui/130). Поэтому запуск
    // запоминается, а не отменяется при повторном монтировании.
    if (boot.current === null) boot.current = load();
  }, [load]);

  const runTurn = useCallback(
    async (text: string, movieId: number | null) => {
      const controller = new AbortController();
      inFlight.current = controller;
      setStatus("busy");
      setProgress(null);

      try {
        const response = await api.sendMessage(text, movieId, {
          onProgress: (event) => setProgress(event.text),
          signal: controller.signal,
        });
        addAgent(response);
        setStatus("ready");
        // Город мог измениться фразой в чате — шапка берёт его из `/session`.
        try {
          const info = await api.session();
          setCity(info.city);
          setConsentGiven(info.consent);
        } catch {
          // Город — подпись шапки; ошибка его обновления ход не ломает.
        }
      } catch (error) {
        if (isAbort(error)) return;
        addError(error);
        setStatus("ready");
      } finally {
        setProgress(null);
      }
    },
    [addAgent, addError, api],
  );

  const send = useCallback(
    (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || status === "busy" || status === "loading") return;
      add({ kind: "user", text: trimmed });
      void runTurn(trimmed, null);
    },
    [add, runTurn, status],
  );

  const pick = useCallback(
    (entryId: number, movie: RecommendedMovie) => {
      if (status === "busy" || status === "loading") return;
      setEntries((current) =>
        current.map((entry) =>
          entry.kind === "agent" && entry.id === entryId
            ? { ...entry, chosenMovieId: movie.movie_id }
            : entry,
        ),
      );
      const text = TEXTS.ticket.select(movie.title);
      add({ kind: "user", text });
      void runTurn(text, movie.movie_id);
    },
    [add, runTurn, status],
  );

  const acceptConsent = useCallback(
    async (accepted: boolean) => {
      if (status === "busy" || status === "loading") return;
      setStatus("busy");
      try {
        const response = await api.consent(accepted);
        addAgent(response);
        setConsentGiven(accepted);
        setStatus("ready");
      } catch (error) {
        addError(error);
        setStatus("ready");
      }
    },
    [addAgent, addError, api, status],
  );

  const applyCity = useCallback((name: string) => setCity(name), []);

  const reset = useCallback(
    (notice?: string) => {
      boot.current = load(notice);
    },
    [load],
  );

  const { activeConsentId, activeTicketsId } = useMemo(() => {
    let consentId: number | null = null;
    let ticketsId: number | null = null;
    for (const entry of entries) {
      if (entry.kind !== "agent") continue;
      if (entry.response.type === "consent") consentId = entry.id;
      if (entry.response.movies.length > 0) ticketsId = entry.id;
    }
    return { activeConsentId: consentId, activeTicketsId: ticketsId };
  }, [entries]);

  /** Сценарий `data`: активная панель определяется в `App`; вкладка «Подбор» — чат. */
  return {
    entries,
    status,
    progress,
    city,
    consentGiven,
    activeConsentId,
    activeTicketsId,
    send,
    pick,
    acceptConsent,
    applyCity,
    reset,
  };
}
