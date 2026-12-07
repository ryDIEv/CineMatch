// Поле ввода — ui/110: единственные кнопки в чате — «Принимаю»/«Не сейчас»
// и «Отправить». Enter отправляет, Shift+Enter переносит строку.
//
// Поле растёт по содержимому до предела из CSS (140 px): при 360 px длинная
// реплика иначе обрезается одной строкой.

import { useLayoutEffect, useRef } from "react";

import { TEXTS } from "../texts";

interface ComposerProps {
  /** Ввод заблокирован: идёт ход или экран в состоянии `loading`. */
  disabled: boolean;
  /** Подсказка о критериях подбора — только на первом экране (ui/110). */
  hint?: string;
  onSend: (text: string) => void;
}

/** Высота поля по содержимому, но не больше предела из CSS. */
function fit(field: HTMLTextAreaElement | null) {
  if (field === null) return;
  field.style.height = "auto";
  const limit = Number.parseFloat(getComputedStyle(field).maxHeight);
  const next = Number.isFinite(limit) ? Math.min(field.scrollHeight, limit) : field.scrollHeight;
  field.style.height = `${next}px`;
}

export function Composer({ disabled, hint, onSend }: ComposerProps) {
  const field = useRef<HTMLTextAreaElement>(null);

  // Первая раскладка: подгоняем высоту под placeholder и размер окна.
  useLayoutEffect(() => {
    fit(field.current);
    const onResize = () => fit(field.current);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const submit = () => {
    const text = field.current?.value.trim() ?? "";
    if (!text || disabled) return;
    if (field.current) field.current.value = "";
    fit(field.current);
    onSend(text);
  };

  return (
    <div className="composer">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <label className="visually-hidden" htmlFor="composer-input">
          {TEXTS.composer.label}
        </label>
        <textarea
          id="composer-input"
          ref={field}
          rows={1}
          placeholder={TEXTS.composer.placeholder}
          disabled={disabled}
          onChange={(event) => fit(event.currentTarget)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              submit();
            }
          }}
        />
        <button className="send" type="submit" disabled={disabled}>
          {TEXTS.composer.send}
        </button>
      </form>
      <p className="composer-hint">{hint ?? ""}</p>
    </div>
  );
}
