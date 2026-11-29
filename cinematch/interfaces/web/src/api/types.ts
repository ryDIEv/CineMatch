// Типы ответов API-слоя — documents/overall/contracts.md §2, documents/ui/130.
//
// Поля повторяют контракт один в один: интерфейс ничего не добавляет к моделям
// и не переименовывает их (ADR-024, NFR-UI-13).

/** `AgentResponse.type` — закрытый перечень, contracts §2.3. */
export type AgentResponseType =
  | "consent"
  | "question"
  | "recommendations"
  | "feedback_question"
  | "confirmation"
  | "message"
  | "error";

/** `AgentResponse.stage` — закрытый перечень, contracts §2.5. */
export type AgentStage = "consent" | "onboarding" | "dialog" | "confirm_delete";

/** Карточка фильма из каталога — contracts §2.1. */
export interface MovieCard {
  movie_id: number;
  tmdb_id: number;
  title: string;
  year: number | null;
  runtime: number | null;
  rating: number | null;
  vote_count: number;
  age_rating: string | null;
  genres: string[];
  poster_url: string | null;
}

/** Карточка в подборке: `MovieCard` + причина — contracts §2.2. */
export interface RecommendedMovie extends MovieCard {
  reason: string;
}

/** Шаг трассы — contracts §2.7. */
export interface AgentTrace {
  step: string;
  action: string;
  summary: string;
}

/** Ответ модуля агентов — contracts §2.3. */
export interface AgentResponse {
  contract_version: string;
  type: AgentResponseType;
  text: string;
  movies: RecommendedMovie[];
  trace: AgentTrace[];
  stage: AgentStage;
  error_code: string | null;
}

/** Состояние при открытии — `GET /api/v1/session`, ui/130. */
export interface SessionInfo {
  consent: boolean;
  city: string | null;
  has_pending_feedback: boolean;
}

/** Вариант города — contracts §2.9. */
export interface CityVariant {
  name: string;
  region: string | null;
  country: string;
  latitude: number;
  longitude: number;
}

/** Элемент истории — data/130 §4.16. */
export interface HistoryItem {
  kind: "rating" | "choice";
  movie: MovieCard;
  rating: number | null;
  mood_match: "yes" | "partly" | "no" | null;
  status: "pending" | "rated" | "dismissed" | null;
  at: string;
}

/** Счётчики удалённого — data/130 §4.17. */
export interface DeletedCounts {
  user_ratings: number;
  user_choices: number;
  sessions: number;
  users: number;
}

/** Ответ `DELETE /api/v1/me` — ui/130. */
export interface DeleteResponse {
  deleted_counts: DeletedCounts;
}

/** Тело ошибки REST-эндпоинта — ui/130, contracts §6. */
export interface ErrorBody {
  code: string;
  message: string;
}

/** События потока `POST /api/v1/messages` — ui/130. */
export interface ProgressEvent {
  step: string;
  text: string;
}
