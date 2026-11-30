// Одна карточка-билет — ui/110 «Карточка-билет», прототип ui/115.
//
// Нажатие на карточку — обычное сообщение «Выбираю «…»» вместе с `movie_id`
// (UC-4); решение принимает агент, поэтому карточка — кнопка: она доступна с
// клавиатуры и нажимается Enter. Внутри кнопки только phrasing-элементы
// (`span`), поэтому разметка валидна, а вид задаёт CSS.
//
// Постер берётся с image.tmdb.org; без постера и без интернета рисуется
// цветная заглушка (ADR-023).

import { useState } from "react";

import type { RecommendedMovie } from "../api/types";
import { formatGenres, formatRating, formatRuntime, posterFallback } from "../format";
import { TEXTS } from "../texts";

interface MovieTicketProps {
  movie: RecommendedMovie;
  disabled: boolean;
  chosen: boolean;
  onPick: () => void;
}

export function MovieTicket({ movie, disabled, chosen, onPick }: MovieTicketProps) {
  const [posterFailed, setPosterFailed] = useState(false);
  const runtime = formatRuntime(movie.runtime);
  const rating = formatRating(movie.rating);

  const meta = [
    movie.year === null ? null : String(movie.year),
    runtime,
    rating === null ? null : `★ ${rating}`,
  ].filter((value): value is string => value !== null);
  const genres = formatGenres(movie.genres);
  const fallback = posterFallback(movie.movie_id);

  return (
    <button
      type="button"
      className="ticket"
      disabled={disabled}
      data-chosen={chosen ? "true" : undefined}
      aria-label={chosen ? TEXTS.ticket.chosen : TEXTS.ticket.label(movie.title, movie.year)}
      onClick={onPick}
    >
      <span
        className="poster"
        style={posterFailed || !movie.poster_url ? { background: fallback } : undefined}
      >
        {movie.poster_url && !posterFailed ? (
          <img
            className="poster-image"
            src={movie.poster_url}
            alt=""
            loading="lazy"
            onError={() => setPosterFailed(true)}
          />
        ) : null}
        {movie.age_rating ? <span className="poster-age">{movie.age_rating}</span> : null}
        <span className="poster-title">{movie.title}</span>
      </span>

      <span className="stub">
        <span className="ticket-meta">
          {meta.map((value) => (
            <span key={value}>{value}</span>
          ))}
        </span>
        {genres ? <span className="ticket-genres">{genres}</span> : null}
        <span className="ticket-reason">{movie.reason}</span>
        <span className="ticket-pick">{chosen ? TEXTS.ticket.chosen : TEXTS.ticket.pick}</span>
      </span>
    </button>
  );
}
