// Согласие: текст и две кнопки — ui/110, agents/110 §2.
//
// Текст правил приходит в `AgentResponse.text` (`type="consent"`) и
// выводится дословно, включая переводы строк. Кнопки «Принимаю» и «Не сейчас»
// есть только здесь: в чате кнопок-вариантов нет (ui/110, «Принципы»).

import { TEXTS } from "../texts";

interface ConsentCardProps {
  text: string;
  /** Кнопки активны только у последней карточки согласия и без хода. */
  active: boolean;
  busy: boolean;
  onAccept: () => void;
  onDecline: () => void;
}

export function ConsentCard({ text, active, busy, onAccept, onDecline }: ConsentCardProps) {
  return (
    <div className="consent">
      <p className="consent-text">{text}</p>
      {active ? (
        <div className="consent-actions">
          <button type="button" className="send" disabled={busy} onClick={onAccept}>
            {TEXTS.consent.accept}
          </button>
          <button type="button" className="ghost" disabled={busy} onClick={onDecline}>
            {TEXTS.consent.decline}
          </button>
        </div>
      ) : null}
    </div>
  );
}
