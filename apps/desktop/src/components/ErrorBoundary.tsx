import { Component, type ErrorInfo, type ReactNode } from "react";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("NEXUS UI error", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex h-full items-center justify-center p-8">
          <div className="panel max-w-md p-6 text-center">
            <h1 className="text-[15px] font-semibold text-[var(--text)]">
              The interface hit an error
            </h1>
            <p className="mt-2 text-[11px] text-[var(--text-faint)]">
              {this.state.error.message || "An unexpected rendering error occurred."}
            </p>
            <button
              type="button"
              className="btn btn-primary mt-4"
              onClick={() => this.setState({ error: null })}
            >
              Try again
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
