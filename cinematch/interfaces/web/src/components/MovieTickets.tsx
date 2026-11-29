// Подборка: от нуля до трёх билетов — ui/110, contracts §5.
//
// При нуле карточек блок не выводится вовсе: остаётся только текст ответа
// («пустая сетка не показывается»). Одна-две карточки не растягиваются на всю
// ширину — это задаёт CSS по атрибуту `data-count`.

import type { RecommendedMovie } from "../api/types";
import { MovieTicket } from "./MovieTicket";

interface MovieTicketsProps {
  movies: RecommendedMovie[];
  /** Выбранная карточка этой подборки; `null` — выбора ещё нет. */
  chosenMovieId: number | null;
  /** Карточки этой подборки неактивны: идёт ход или реакция уже была. */
  disabled: boolean;
  onPick: (movie: RecommendedMovie) => void;
}

export function MovieTickets({ movies, chosenMovieId, disabled, onPick }: MovieTicketsProps) {
  if (movies.length === 0) return null;

  return (
    <div className="tickets" data-count={movies.length}>
      {movies.map((movie) => {
        const chosen = chosenMovieId === movie.movie_id;
        return (
          <div className="ticket-item" key={movie.movie_id}>
            <MovieTicket
              movie={movie}
              disabled={disabled || chosenMovieId !== null}
              chosen={chosen}
              onPick={() => onPick(movie)}
            />
          </div>
        );
      })}
    </div>
  );
}
