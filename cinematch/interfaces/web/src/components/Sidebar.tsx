// Боковая панель: «Подбор», «История и оценки», «Мои данные» — ui/110.
//
// На узком экране панель становится верхней полосой (styles.css, 900 px);
// разметка одна и та же, поэтому клавиатурный порядок не меняется.

import { TEXTS } from "../texts";

export type Screen = "chat" | "history" | "data";

interface SidebarProps {
  screen: Screen;
  onNavigate: (screen: Screen) => void;
  /** Кнопки панели — цель возврата фокуса после закрытия панели поверх чата. */
  navRefs: Record<Screen, HTMLButtonElement | null>;
  registerRef: (screen: Screen, node: HTMLButtonElement | null) => void;
}

const NAV: { screen: Screen; label: string }[] = [
  { screen: "chat", label: TEXTS.nav.chat },
  { screen: "history", label: TEXTS.nav.history },
  { screen: "data", label: TEXTS.nav.data },
];

export function Sidebar({ screen, onNavigate, navRefs, registerRef }: SidebarProps) {
  return (
    <aside className="sidebar">
      <div className="brand">
        Cine<span>Match</span>
      </div>
      <nav aria-label={TEXTS.brand}>
        {NAV.map(({ screen: target, label }) => (
          <button
            key={target}
            type="button"
            className="nav"
            aria-current={screen === target ? "true" : undefined}
            ref={(node) => {
              registerRef(target, node);
              navRefs[target] = node;
            }}
            onClick={() => onNavigate(target)}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className="sidebar-foot">{TEXTS.attribution}</div>
    </aside>
  );
}
