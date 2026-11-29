// Форматирование значений карточки и истории — ui/110 (карточка-билет).
//
// Формат повторяет прототип: «2014», «1 ч 38 мин», «★ 7,8», «драма, комедия».
// Подписи вроде «ч»/«мин» — единицы измерения, а не фразы интерфейса.

/** Длительность в минутах → «1 ч 38 мин», «48 мин». */
export function formatRuntime(minutes: number | null): string | null {
  if (minutes === null || minutes <= 0) return null;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours === 0) return `${minutes} мин`;
  if (rest === 0) return `${hours} ч`;
  return `${hours} ч ${rest} мин`;
}

/** Рейтинг TMDB 0–10 с десятичной запятой → «7,8». */
export function formatRating(rating: number | null): string | null {
  if (rating === null) return null;
  return rating.toLocaleString("ru-RU", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
}

/** Жанры в нижнем регистре, как в прототипе: «драма, комедия». */
export function formatGenres(genres: string[]): string {
  return genres.map((genre) => genre.toLocaleLowerCase("ru-RU")).join(", ");
}

/** Дата истории → «7 ноября 2026». */
export function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("ru-RU", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

/**
 * Детерминированный фон постера, если `poster_url` пуст.
 *
 * ADR-023: без интернета постеры не показываются, карточка рисуется с цветной
 * заглушкой. Цвет выводится из `movie_id`, поэтому не меняется между
 * запросами.
 */
export function posterFallback(movieId: number): string {
  const hue = (movieId * 47) % 360;
  const second = (hue + 24) % 360;
  return `linear-gradient(160deg, hsl(${hue} 34% 42%), hsl(${second} 38% 18%) 75%)`;
}
