import type { components } from "../api/schema.gen";

type Todo = components["schemas"]["TodoOut"];

const isUrl = (s: string | null) => s !== null && /^https?:\/\//.test(s);

/** はじめから見せる数。残りは「ほかに◯件」に折りたたむ */
export const TODO_VISIBLE = 6;

const todoKey = (t: Todo, i: number) => `${t.kind}-${t.support_id ?? t.errand_id ?? i}`;

function TodoItem({ t }: { t: Todo }) {
  return (
    <li>
      <strong>{t.title}</strong>
      {t.needs_review && <span className="todo__review">内容を確認中</span>}
      {t.reason && <p className="todo__reason">{t.reason}</p>}
      {t.detail && <p>{t.detail}</p>}
      {t.source_url && (
        <p className="todo__source">
          {isUrl(t.source_url) ? (
            <a href={t.source_url} target="_blank" rel="noreferrer">
              出典を開く（{new URL(t.source_url).hostname}）
            </a>
          ) : (
            `出典：${t.source_url}`
          )}
        </p>
      )}
    </li>
  );
}

/** 返す前にやること（API が並べた順） */
export function TodoList({ todo }: { todo: Todo[] }) {
  const rest = todo.slice(TODO_VISIBLE);
  return (
    <>
      <ol className="todo">
        {todo.slice(0, TODO_VISIBLE).map((t, i) => (
          <TodoItem key={todoKey(t, i)} t={t} />
        ))}
      </ol>
      {rest.length > 0 && (
        <details className="todo-rest">
          <summary>ほかに{rest.length}件</summary>
          <ol className="todo" start={TODO_VISIBLE + 1}>
            {rest.map((t, i) => (
              <TodoItem key={todoKey(t, i)} t={t} />
            ))}
          </ol>
        </details>
      )}
    </>
  );
}
