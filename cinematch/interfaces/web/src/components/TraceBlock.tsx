// «Как агент выбирал» — свёрнутая трасса хода, ui/110.
//
// Шаги `step`, `action`, `summary` формирует код оркестратора (contracts §2.7);
// интерфейс только выводит их и ничего не досочиняет. По умолчанию свёрнуто,
// раскрывается одним нажатием — нативный `<details>` доступен с клавиатуры.

import type { AgentTrace } from "../api/types";
import { TEXTS } from "../texts";

interface TraceBlockProps {
  trace: AgentTrace[];
}

export function TraceBlock({ trace }: TraceBlockProps) {
  if (trace.length === 0) return null;

  return (
    <details className="trace">
      <summary>{TEXTS.trace.summary}</summary>
      <ol>
        {trace.map((step, index) => (
          <li key={`${step.step}-${index}`}>
            <span>{step.step}: </span>
            <code>{step.action}</code>
            <span> — {step.summary}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
