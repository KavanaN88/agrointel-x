import { Component, type ErrorInfo, type ReactNode } from "react";

/** Catches render errors so a bug shows a readable message (with the real error) instead of a blank screen. */
export default class ErrorBoundary extends Component<{ children: ReactNode; label?: string; compact?: boolean }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error, info: ErrorInfo) { console.error("UI error in", this.props.label ?? "page", error, info.componentStack); }
  render() {
    const e = this.state.error;
    if (!e) return this.props.children;
    return (
      <div className="note error err-boundary" role="alert">
        <b>{this.props.label ? `${this.props.label}: ` : ""}Something went wrong while showing this part of the page.</b>
        <pre>{e.message}</pre>
        <button className="btn ghost sm" onClick={() => this.setState({ error: null })}>Try again</button>{" "}
        {!this.props.compact && <button className="btn ghost sm" onClick={() => location.reload()}>Reload page</button>}
      </div>
    );
  }
}
