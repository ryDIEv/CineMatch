// «История и оценки» — ui/110, UC-10.
//
// Список: постер, название, год, оценка (или статус выбора), дата; новые
// сверху — порядок задаёт `GET /api/v1/history` (data/130 §4.16). Источник
// оценки не выводится: поля `source` в `HistoryItem` нет.

import { useEffect, useState } from "react";

import type { ApiClient } from "../api/client";
import type { HistoryItem, MovieCard } from "../api/types";
import { formatDate, posterFallback } from "../format";
import { TEXTS } from "../texts";

interface HistoryPanelProps {
  api: ApiClient;
}

/** Подпись статуса выбора: «выбрал и не оценил» — data/130 §4.16. */
const STATUS_LABEL: Record<string, string> = {
  pending: "выбор без оценки",
  rated: "оценено",
  dismissed: "выбор отменён",
};

/** Постер или цветная заглушка — как в карточке-билете (ADR-023). */
function HistoryPoster({ movie }: { movie: MovieCard }) {
  const [failed, setFailed] = useState(false);
  const showImage = movie.poster_url !== null && !failed;

  return (
    <div
      className="drawer-poster"
      style={showImage ? undefined : { background: posterFallback(movie.movie_id) }}
    >
      {showImage ? (
        <img src={movie.poster_url ?? ""} alt="" loading="lazy" onError={() => setFailed(true)} />
      ) : null}
    </div>
  );
}

export function HistoryPanel({ api }: HistoryPanelProps) {
  const [items, setItems] = useState<HistoryItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .history()
      .then((next) => {
        if (alive) setItems(next);
      })
      .catch((reason: unknown) => {
        if (!alive) return;
        // Пустое тело ответа (502 от nginx, обрыв) не должно оставлять панель
        // на скелетоне: показываем фразу состояния экрана `unavailable`.
        const text = reason instanceof Error ? reason.message : "";
        setError(text || TEXTS.unavailable);
      });
    return () => {
      alive = false;
    };
  }, [api]);

  if (error) {
    return (
      <p className="drawer-empty" role="alert">
        {error || TEXTS.unavailable}
      </p>
    );
  }

  if (items === null) {
    return <div className="skeleton" aria-hidden="true"><div className="skeleton-line" /><div className="skeleton-line" /></div>;
  }

  if (items.length === 0) {
    return <p className="drawer-empty">{TEXTS.history.empty}</p>;
  }

  return (
    <div>
      {items.map((item) => {
        const { movie } = item;
        const score =
          item.kind === "rating" && item.rating !== null ? String(item.rating) : null;
        const status =
          item.kind === "choice" && item.status ? STATUS_LABEL[item.status] : null;

        return (
          <div className="drawer-row" key={`${item.kind}-${movie.movie_id}-${item.at}`}>
            <HistoryPoster movie={movie} />
            <div className="drawer-row-text">
              <p className="drawer-row-title">{movie.title}</p>
              <small>
                {[movie.year === null ? null : String(movie.year), status, formatDate(item.at)]
                  .filter((part): part is string => Boolean(part))
                  .join(", ")}
              </small>
            </div>
            {score === null ? null : <div className="drawer-score">{score}</div>}
          </div>
        );
      })}
    </div>
  );
}
