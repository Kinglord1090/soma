import { Component } from "react";
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = {
      error: null
    };
  }
  static getDerivedStateFromError(error) {
    return {
      error
    };
  }
  componentDidCatch(error, info) {
    console.error("SOMA UI crashed:", error, info);
  }
  render() {
    if (this.state.error) {
      return <div className="h-screen w-screen flex items-center justify-center bg-bg text-text px-6">
          <div className="max-w-md text-center space-y-3">
            <div className="text-sm text-ink-red">Something went wrong rendering this page.</div>
            <div className="text-xs text-text-faint font-mono break-words">{String(this.state.error?.message || this.state.error)}</div>
            <button onClick={() => window.location.reload()} className="text-xs text-secondary-bright border border-secondary-dim rounded px-3 py-1.5 hover:bg-secondary-dim/20">
              reload
            </button>
          </div>
        </div>;
    }
    return this.props.children;
  }
}
