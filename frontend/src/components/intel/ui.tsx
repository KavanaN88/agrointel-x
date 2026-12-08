import type { ReactNode } from "react";
import { useT } from "../../i18n";
import ErrorBoundary from "../ErrorBoundary";
import { Card } from "../common";

export const Skeleton = ({ rows = 3 }: { rows?: number }) => <div className="skel" aria-busy="true" aria-label="loading">{Array.from({ length: rows }, (_, i) => <i key={i} style={{ width: `${90 - i * 15}%` }} />)}</div>;

/** One dashboard section with its own loading, error (with retry) and empty state, isolated by an error boundary. */
export function Panel({ title, actions, loading, error, onRetry, empty, children, className }: {
  title: ReactNode; actions?: ReactNode; loading?: boolean; error?: string; onRetry?: () => void; empty?: ReactNode; children?: ReactNode; className?: string;
}) {
  const { t } = useT();
  return (
    <Card title={title} actions={actions} className={className}>
      <ErrorBoundary label={typeof title === "string" ? title : undefined} compact>
        {loading ? <Skeleton /> : error ? <div className="note error" role="alert">{error} {onRetry && <button className="btn ghost sm" onClick={onRetry}>{t("common.retry")}</button>}</div>
          : empty ? <div className="empty">{empty}</div> : children}
      </ErrorBoundary>
    </Card>
  );
}
