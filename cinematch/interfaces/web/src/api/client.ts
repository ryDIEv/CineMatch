// Клиент REST API и потока — ui/130, contracts §2.
//
// Эндпоинты и тела запросов повторяют ui/130 один в один; тексты ошибок и
// ответов интерфейс получает с сервера и показывает дословно (contracts §6,
// п. 2). Своих запросов и полей клиент не добавляет (ADR-024).

import { NetworkError, ServiceError } from "./errors";
import { readSse } from "./sse";
import type {
  AgentResponse,
  CityVariant,
  DeleteResponse,
  HistoryItem,
  ProgressEvent,
  SessionInfo,
} from "./types";

/** Базовый путь API — ui/130: `/api/v1`. */
const BASE = "/api/v1";

/** Предел истории — `GET /api/v1/history?limit=50`, contracts §8. */
const HISTORY_LIMIT = 50;

/** Элемент списка городов: вариант или подпись варианта через запятую. */
export function cityLabel(city: Pick<CityVariant, "name" | "region">): string {
  return city.region ? `${city.name}, ${city.region}` : city.name;
}

/** Тело ошибки REST-эндпоинта — `{"code", "message"}`, ui/130. */
function parseErrorBody(raw: unknown): { code: string | null; message: string | null } {
  if (typeof raw !== "object" || raw === null) return { code: null, message: null };
  const body = raw as Record<string, unknown>;
  const code = typeof body.code === "string" ? body.code : null;
  const message = typeof body.message === "string" ? body.message : null;
  return { code, message };
}

export interface StreamHandlers {
  /** Очередная фраза хода работы — ui/130, contracts §3. */
  onProgress: (event: ProgressEvent) => void;
  /** Отмена чтения потока (уход со страницы). */
  signal?: AbortSignal;
}

export class ApiClient {
  private readonly base: string;

  constructor(base: string = BASE) {
    this.base = base;
  }

  /** Запрос без потока: JSON-ответ или `ServiceError` с текстом сервера. */
  private async request<T>(path: string, init: RequestInit = {}): Promise<T> {
    let response: Response;
    try {
      response = await fetch(`${this.base}${path}`, {
        ...init,
        headers: {
          Accept: "application/json",
          ...(init.body === undefined ? {} : { "Content-Type": "application/json" }),
          ...init.headers,
        },
      });
    } catch {
      // Сеть, DNS, backend не поднят — фраза состояния экрана `unavailable`.
      throw new NetworkError();
    }

    if (!response.ok) {
      let body: { code: string | null; message: string | null } = { code: null, message: null };
      try {
        body = parseErrorBody(await response.json());
      } catch {
        // Не JSON — считаем, что ответ не по контракту.
      }
      throw new ServiceError(
        body.message ?? "",
        response.status,
        body.code,
      );
    }

    try {
      return (await response.json()) as T;
    } catch {
      throw new NetworkError();
    }
  }

  /** `GET /api/v1/session` — согласие, город, ожидающая оценка. */
  async session(): Promise<SessionInfo> {
    return this.request<SessionInfo>("/session");
  }

  /** `POST /api/v1/consent` — согласие кнопкой, ответ без потока. */
  async consent(accepted: boolean): Promise<AgentResponse> {
    return this.request<AgentResponse>("/consent", {
      method: "POST",
      body: JSON.stringify({ accepted }),
    });
  }

  /** `GET /api/v1/history` — история оценок и выборов. */
  async history(): Promise<HistoryItem[]> {
    const body = await this.request<{ items: HistoryItem[] }>(`/history?limit=${HISTORY_LIMIT}`);
    return body.items;
  }

  /** `GET /api/v1/cities?query=…` — варианты города. */
  async cities(query: string): Promise<CityVariant[]> {
    const body = await this.request<{ items: CityVariant[] }>(
      `/cities?query=${encodeURIComponent(query.trim())}`,
    );
    return body.items;
  }

  /** `PUT /api/v1/settings` — сохранить город и координаты. */
  async saveCity(city: {
    city: string;
    latitude: number;
    longitude: number;
  }): Promise<{ city: string; latitude: number; longitude: number }> {
    return this.request<{ city: string; latitude: number; longitude: number }>("/settings", {
      method: "PUT",
      body: JSON.stringify(city),
    });
  }

  /** `DELETE /api/v1/me` — удалить данные пользователя. */
  async deleteMe(): Promise<DeleteResponse> {
    return this.request<DeleteResponse>("/me", { method: "DELETE" });
  }

  /**
   * `POST /api/v1/messages` — ход агента потоком SSE (ui/130, ui/146 §1).
   *
   * Ошибки проверки входа (`400`, `409`, `503`) приходят JSON-ответом до
   * открытия потока; ошибки хода — событием `error` внутри потока. Оба случая
   * превращаются в `ServiceError` с дословным текстом contracts §6.
   */
  async sendMessage(
    text: string,
    movieId: number | null,
    handlers: StreamHandlers,
  ): Promise<AgentResponse> {
    const body: { text: string; movie_id?: number } = { text };
    if (movieId !== null) body.movie_id = movieId;

    let response: Response;
    try {
      response = await fetch(`${this.base}/messages`, {
        method: "POST",
        headers: { Accept: "text/event-stream", "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: handlers.signal,
      });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") throw error;
      throw new NetworkError();
    }

    if (!response.ok) {
      let parsed: { code: string | null; message: string | null } = { code: null, message: null };
      try {
        parsed = parseErrorBody(await response.json());
      } catch {
        // Не JSON — ответ не по контракту.
      }
      throw new ServiceError(parsed.message ?? "", response.status, parsed.code);
    }

    if (!response.body) throw new NetworkError();

    for await (const frame of readSse(response.body)) {
      if (frame.event === "progress") {
        handlers.onProgress(JSON.parse(frame.data) as ProgressEvent);
      } else if (frame.event === "response") {
        return JSON.parse(frame.data) as AgentResponse;
      } else if (frame.event === "error") {
        const error = JSON.parse(frame.data) as { code?: string; message?: string };
        throw new ServiceError(error.message ?? "", response.status, error.code ?? null);
      }
    }

    // Поток закрылся без итогового события: связь оборвалась (ADR-020).
    throw new NetworkError();
  }
}
