// Каркас веб-приложения — ui/110: боковая панель, сцена, панели поверх чата.
//
// Экраны: «Подбор» (чат), «История и оценки» и «Мои данные». Последние два
// открываются панелью поверх чата, чтобы диалог не терялся (ui/110,
// «Навигация»). Состояние сессии, потока и ленты — в `useChat`.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiClient } from "./api/client";
import { Composer } from "./components/Composer";
import { DataPanel } from "./components/DataPanel";
import { Drawer } from "./components/Drawer";
import { FeedSkeleton } from "./components/FeedSkeleton";
import { HistoryPanel } from "./components/HistoryPanel";
import { MessageList } from "./components/MessageList";
import { Sidebar, type Screen } from "./components/Sidebar";
import { useChat } from "./state/useChat";
import { TEXTS } from "./texts";

export function App() {
  // Один клиент на приложение: базовый путь `/api/v1` (ui/130).
  const api = useMemo(() => new ApiClient(), []);
  const chat = useChat(api);
  const [panel, setPanel] = useState<Screen | null>(null);
  const navRefs = useRef<Record<Screen, HTMLButtonElement | null>>({
    chat: null,
    history: null,
    data: null,
  });

  // Панель поверх чата открывается с клавиатуры так же, как мышью: фокус
  // возвращается на кнопку, с которой её открыли (NFR-UI-08).
  const closePanel = useCallback(() => {
    setPanel((current) => {
      const target = current ?? "chat";
      navRefs.current[target]?.focus();
      return null;
    });
  }, []);

  useEffect(() => {
    if (panel === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") closePanel();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [panel, closePanel]);

  const navigate = (screen: Screen) => {
    if (screen === "chat") {
      setPanel(null);
      return;
    }
    setPanel(screen);
  };

  const busy = chat.status === "busy";

  return (
    <div className="app">
      <Sidebar
        screen={panel ?? "chat"}
        onNavigate={navigate}
        navRefs={navRefs.current}
        registerRef={(screen, node) => {
          navRefs.current[screen] = node;
        }}
      />

      <section className="stage">
        <header className="topbar">
          <div className="city">{chat.city ?? TEXTS.noCity}</div>
        </header>

        {chat.status === "loading" ? (
          <FeedSkeleton />
        ) : (
          <MessageList
            entries={chat.entries}
            busy={busy}
            progress={chat.progress}
            activeConsentId={chat.activeConsentId}
            activeTicketsId={chat.activeTicketsId}
            onAccept={() => void chat.acceptConsent(true)}
            onDecline={() => void chat.acceptConsent(false)}
            onPick={chat.pick}
          />
        )}

        <Composer
          disabled={chat.status === "loading" || busy}
          hint={chat.entries.length === 0 ? TEXTS.composer.hint : undefined}
          onSend={chat.send}
        />
      </section>

      {panel === "history" ? (
        <Drawer title={TEXTS.history.title} onClose={closePanel}>
          <HistoryPanel api={api} />
        </Drawer>
      ) : null}

      {panel === "data" ? (
        <Drawer title={TEXTS.data.title} onClose={closePanel}>
          <DataPanel
            api={api}
            city={chat.city}
            consentGiven={chat.consentGiven}
            onCitySaved={chat.applyCity}
            onDeleted={() => {
              setPanel(null);
              // Повторное открытие: без согласия `/start` снова вернёт карточку
              // согласия, а в ленте останется подтверждение удаления — agents/110 §5.
              chat.reset(TEXTS.data.deleted);
            }}
          />
        </Drawer>
      ) : null}
    </div>
  );
}
