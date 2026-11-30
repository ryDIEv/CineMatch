// «Мои данные» — ui/110, UC-11, UC-7.
//
// Город: поле с вариантами «Казань, Татарстан» (`GET /api/v1/cities`),
// сохранение через `PUT /api/v1/settings`. Несколько вариантов — подсказка и
// список (ui/110), пустой список — текст `CITY_NOT_FOUND` (contracts §6).
// Удаление данных — запрос подтверждения из agents/110 §5 с кнопками
// «Удалить» и «Отмена» (ui/110) и `DELETE /api/v1/me`.

import { useEffect, useRef, useState } from "react";

import type { ApiClient } from "../api/client";
import { cityLabel } from "../api/client";
import { NetworkError, ServiceError } from "../api/errors";
import type { CityVariant } from "../api/types";
import { TEXTS } from "../texts";

interface DataPanelProps {
  api: ApiClient;
  city: string | null;
  /** Согласие из `GET /session`: строка «Согласие» в «Моих данных». */
  consentGiven: boolean;
  /** После сохранения города шапка чата берёт новое значение. */
  onCitySaved: (city: string) => void;
  /** После удаления данных приложение начинается с согласия. */
  onDeleted: () => void;
}

type CityStatus = "idle" | "clarify" | "saved" | "error";

/** Пауза после последнего нажатия клавиши перед запросом вариантов, мс. */
const SUGGEST_DELAY_MS = 250;

interface CityFeedback {
  state: CityStatus;
  text: string;
}

export function DataPanel({ api, city, consentGiven, onCitySaved, onDeleted }: DataPanelProps) {
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<CityVariant[]>([]);
  const [feedback, setFeedback] = useState<CityFeedback>({ state: "idle", text: "" });
  const [saving, setSaving] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const listId = "city-list";
  const requestId = useRef(0);
  const suggestTimer = useRef(0);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      window.clearTimeout(suggestTimer.current);
    };
  }, []);

  const message = (error: unknown): string => {
    if (error instanceof ServiceError) return error.message || TEXTS.data.notFound;
    if (error instanceof NetworkError) return TEXTS.unavailable;
    return TEXTS.unavailable;
  };

  const save = async (variant: CityVariant) => {
    setSaving(true);
    try {
      const saved = await api.saveCity({
        city: cityLabel(variant),
        latitude: variant.latitude,
        longitude: variant.longitude,
      });
      if (!alive.current) return;
      onCitySaved(saved.city);
      setQuery(saved.city);
      setOptions([]);
      setFeedback({ state: "saved", text: TEXTS.data.saved });
    } catch (error) {
      if (!alive.current) return;
      setFeedback({ state: "error", text: message(error) });
    } finally {
      if (alive.current) setSaving(false);
    }
  };

  /** Поиск вариантов: один — сохраняем, несколько — уточняем (UC-11). */
  const search = async (raw: string) => {
    const text = raw.trim();
    if (!text || saving) return;

    // Полная подпись из списка («Кировск, Мурманская область») — это выбор, а
    // не запрос: `resolve_city` такого названия не знает (ui/130).
    const exact = options.find((variant) => cityLabel(variant) === text);
    if (exact) {
      await save(exact);
      return;
    }

    const current = ++requestId.current;
    setFeedback({ state: "idle", text: "" });
    setOptions([]);

    try {
      const found = await api.cities(text);
      // Ответ устарел: пользователь уже отправил следующий запрос.
      if (!alive.current || current !== requestId.current) return;
      if (found.length === 0) {
        setFeedback({ state: "error", text: TEXTS.data.notFound });
        return;
      }
      if (found.length === 1) {
        await save(found[0]);
        return;
      }
      setOptions(found);
      setFeedback({ state: "clarify", text: TEXTS.data.clarify });
    } catch (error) {
      if (!alive.current || current !== requestId.current) return;
      setFeedback({ state: "error", text: message(error) });
    }
  };

  /**
   * Ввод: варианты появляются по мере набора, как в прототипе.
   *
   * `GET /api/v1/cities` — единственный источник вариантов (ui/130), поэтому
   * запрос уходит после короткой паузы в наборе, а ответ устаревшего запроса
   * отбрасывается по номеру.
   */
  const suggest = (raw: string) => {
    const text = raw.trim();
    const current = ++requestId.current;
    setFeedback({ state: "idle", text: "" });
    setOptions([]);
    window.clearTimeout(suggestTimer.current);
    if (text.length < 2) return;

    suggestTimer.current = window.setTimeout(() => {
      void (async () => {
        try {
          const found = await api.cities(text);
          if (!alive.current || current !== requestId.current) return;
          if (found.length > 1) {
            setOptions(found);
            // ui/110: несколько подходящих городов — та же подсказка, что и
            // после нажатия «Сохранить город».
            setFeedback({ state: "clarify", text: TEXTS.data.clarify });
          }
        } catch (error) {
          // Подсказка не удалась — сервер недоступен или ответ не по
          // контракту: показываем фразу состояния, а не молчим.
          if (!alive.current || current !== requestId.current) return;
          setFeedback({ state: "error", text: message(error) });
        }
      })();
    }, SUGGEST_DELAY_MS);
  };

  const remove = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteMe();
      if (!alive.current) return;
      onDeleted();
    } catch (error) {
      if (!alive.current) return;
      setDeleteError(message(error));
    } finally {
      if (alive.current) setDeleting(false);
    }
  };

  const expanded = options.length > 0;

  return (
    <div>
      <dl className="drawer-facts">
        <dt>{TEXTS.data.cityLabel}</dt>
        <dd>{city ?? TEXTS.noCity}</dd>
        <dd>
          <small>{TEXTS.data.cityHint}</small>
        </dd>
      </dl>

      <div className="city-search">
        <label className="visually-hidden" htmlFor="city-input">
          {TEXTS.data.cityLabel}
        </label>
        <input
          id="city-input"
          type="text"
          value={query}
          placeholder={TEXTS.data.cityPlaceholder}
          autoComplete="off"
          role="combobox"
          aria-expanded={expanded}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-invalid={feedback.state === "error" ? true : undefined}
          disabled={saving}
          onChange={(event) => {
            const value = event.target.value;
            setQuery(value);
            suggest(value);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              void search(event.currentTarget.value);
            }
            if (event.key === "Escape") {
              setOptions([]);
              setFeedback({ state: "idle", text: "" });
            }
          }}
        />
        <button
          type="button"
          className="ghost"
          disabled={saving}
          onClick={() => void search(query)}
        >
          {TEXTS.data.save}
        </button>
      </div>

      <ul className="city-list" id={listId} hidden={!expanded}>
        {options.map((variant, index) => (
          <li key={`${variant.name}-${variant.region ?? ""}-${variant.latitude}-${index}`}>
            <button
              type="button"
              aria-label={TEXTS.data.chooseCity(cityLabel(variant))}
              disabled={saving}
              onClick={() => {
                setQuery(cityLabel(variant));
                void save(variant);
              }}
            >
              {cityLabel(variant)}
            </button>
          </li>
        ))}
      </ul>

      <p className="city-status" role="status" data-state={feedback.state}>
        {feedback.text}
      </p>

      <dl className="drawer-facts">
        <dt>{TEXTS.data.consentLabel}</dt>
        <dd>{consentGiven ? TEXTS.data.consentGiven : TEXTS.data.consentMissing}</dd>
        <dd>{TEXTS.data.stored}</dd>
      </dl>

      {confirmingDelete ? (
        <div className="delete-question">
          <p>{TEXTS.deletePrompt}</p>
          <div className="delete-actions">
            <button type="button" className="send" disabled={deleting} onClick={() => void remove()}>
              {TEXTS.data.deleteConfirm}
            </button>
            <button
              type="button"
              className="ghost"
              disabled={deleting}
              onClick={() => {
                setConfirmingDelete(false);
                setDeleteError(null);
              }}
            >
              {TEXTS.data.deleteCancel}
            </button>
          </div>
          {deleteError ? <p role="alert">{deleteError}</p> : null}
        </div>
      ) : (
        <div className="delete-actions">
          <button
            type="button"
            className="ghost"
            onClick={() => {
              setConfirmingDelete(true);
              setDeleteError(null);
            }}
          >
            {TEXTS.data.deleteAction}
          </button>
        </div>
      )}
    </div>
  );
}
