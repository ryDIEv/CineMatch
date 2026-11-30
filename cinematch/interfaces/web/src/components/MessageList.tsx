// Лента чата: ответы агента, сообщения пользователя, служебные строки.
//
// `AgentResponse` показывается целиком и без переписывания: текст, карточки
// (0–3), трасса, согласие. Текст, карточки и трасса — отдельные блоки ленты,
// как в прототипе: колонка текста уже (640 px), а подборка занимает всю ширину
// ленты, иначе три билета сжимаются до нечитаемых. Пока идёт ход, строка
// `progress` стоит в конце ленты (ui/110, состояние `streaming`).

import { useEffect, useRef } from "react";

import type { AgentResponse, RecommendedMovie } from "../api/types";
import type { AgentEntry, FeedEntry } from "../state/useChat";
import { ConsentCard } from "./ConsentCard";
import { MovieTickets } from "./MovieTickets";
import { TraceBlock } from "./TraceBlock";

interface MessageListProps {
  entries: FeedEntry[];
  busy: boolean;
  progress: string | null;
  activeConsentId: number | null;
  activeTicketsId: number | null;
  onAccept: () => void;
  onDecline: () => void;
  onPick: (entryId: number, movie: RecommendedMovie) => void;
}

interface AgentMessageProps {
  entry: AgentEntry;
  response: AgentResponse;
  busy: boolean;
  activeConsentId: number | null;
  activeTicketsId: number | null;
  /** Последняя запись ленты: кнопки согласия живут только в ней. */
  isLast: boolean;
  onAccept: () => void;
  onDecline: () => void;
  onPick: (entryId: number, movie: RecommendedMovie) => void;
}

function AgentMessage({
  entry,
  response,
  busy,
  activeConsentId,
  activeTicketsId,
  isLast,
  onAccept,
  onDecline,
  onPick,
}: AgentMessageProps) {
  // Карточки выбираются только в последней подборке и только без хода (UC-4).
  const pickable = entry.id === activeTicketsId && !busy;

  return (
    <>
      {response.type === "consent" ? (
        <div className="consent-wrap">
          <ConsentCard
            text={response.text}
            active={entry.id === activeConsentId && isLast}
            busy={busy}
            onAccept={onAccept}
            onDecline={onDecline}
          />
        </div>
      ) : (
        <div className="message-agent" data-type={response.type}>
          {response.text}
        </div>
      )}

      <MovieTickets
        movies={response.movies}
        chosenMovieId={entry.chosenMovieId}
        disabled={!pickable}
        onPick={(movie) => onPick(entry.id, movie)}
      />

      <TraceBlock trace={response.trace} />
    </>
  );
}

export function MessageList({
  entries,
  busy,
  progress,
  activeConsentId,
  activeTicketsId,
  onAccept,
  onDecline,
  onPick,
}: MessageListProps) {
  const feed = useRef<HTMLDivElement>(null);

  // Новая реплика, фраза хода или карточки — внизу ленты (прототип: scroll()).
  // Прокрутка плавная, но при prefers-reduced-motion её отключает CSS.
  useEffect(() => {
    const node = feed.current;
    if (node === null) return;
    node.scrollTop = node.scrollHeight;
  }, [entries, progress]);

  return (
    <div
      className="feed"
      id="feed"
      ref={feed}
      aria-live="polite"
      aria-busy={busy}
    >
      <div className="feed-inner">
        {entries.map((entry, index) => {
          if (entry.kind === "user") {
            return (
              <div className="message-user" key={entry.id}>
                {entry.text}
              </div>
            );
          }
          if (entry.kind === "system") {
            return (
              <div className="message-system" data-tone={entry.tone} key={entry.id}>
                {entry.text}
              </div>
            );
          }
          return (
            <AgentMessage
              key={entry.id}
              entry={entry}
              response={entry.response}
              busy={busy}
              activeConsentId={activeConsentId}
              activeTicketsId={activeTicketsId}
              isLast={index === entries.length - 1}
              onAccept={onAccept}
              onDecline={onDecline}
              onPick={onPick}
            />
          );
        })}

        {progress ? (
          <div className="progress" role="status">
            <span className="reel" aria-hidden="true" />
            <span>{progress}</span>
          </div>
        ) : null}
      </div>
    </div>
  );
}
