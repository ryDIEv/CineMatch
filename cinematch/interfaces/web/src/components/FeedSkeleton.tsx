// Загрузка: скелетон ленты и недоступное поле ввода — ui/110, состояние `loading`.

export function FeedSkeleton() {
  return (
    <div className="feed">
      <div className="feed-inner">
        <div className="skeleton" aria-hidden="true">
          <div className="skeleton-line" />
          <div className="skeleton-line" />
          <div className="skeleton-line" />
        </div>
      </div>
    </div>
  );
}
