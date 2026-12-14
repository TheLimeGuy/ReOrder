import { Component, ErrorInfo, ReactNode } from "react";
import { Button } from "flowbite-react";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string | null;
}

/**
 * Top-level React error boundary preventing uncaught render exceptions from
 * blanking the entire application without recovery controls.
 */
export class ErrorBoundary extends Component<
  ErrorBoundaryProps,
  ErrorBoundaryState
> {
  state: ErrorBoundaryState = {
    hasError: false,
    message: null,
  };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error.message || "Unexpected rendering error",
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Uncaught application error:", error, info.componentStack);
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="mx-auto my-12 max-w-lg rounded-xl border border-red-200 bg-white p-6 text-center shadow-sm dark:border-red-900/60 dark:bg-neutral-950">
        <h1 className="text-lg font-bold text-red-700 dark:text-red-300">
          Something went wrong
        </h1>
        <p className="mt-2 text-sm text-gray-700 dark:text-neutral-300">
          {this.state.message || "An unexpected error occurred while rendering."}
        </p>
        <div className="mt-4 flex justify-center gap-2">
          <Button
            size="sm"
            color="blue"
            onClick={() => this.setState({ hasError: false, message: null })}
          >
            Try Again
          </Button>
          <Button
            size="sm"
            color="light"
            onClick={() => window.location.assign("/")}
          >
            Reload App
          </Button>
        </div>
      </div>
    );
  }
}
