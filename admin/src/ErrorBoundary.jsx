import { Component } from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { Button } from './kit';
import { isChunkLoadError } from './chunkError';

/**
 * Catches render errors in a section of the panel so a single bad response
 * can't blank the whole app. Give it a `resetKey` (e.g. the active tab) to
 * clear the error when the user navigates elsewhere. `onGoHome`, when given,
 * adds a "Go to Overview" button next to "Try again".
 */
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null, resetKey: props.resetKey };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  static getDerivedStateFromProps(props, state) {
    if (props.resetKey !== state.resetKey) {
      return { error: null, resetKey: props.resetKey };
    }
    return null;
  }

  componentDidCatch(error, info) {
    console.error('Admin panel render error:', error, info?.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const { onGoHome } = this.props;
    if (isChunkLoadError(error)) {
      return (
        <div className="flex items-center justify-center py-16 md:py-20">
          <section className="bg-card border border-line rounded-2xl shadow-card p-5 md:p-7 min-w-0 max-w-full box-border animate-slideIn">
            <div className="flex flex-col items-center gap-3.5 px-3 py-6 text-center max-w-[440px] mx-auto">
              <span className="w-14 h-14 rounded-2xl bg-jade-container text-jade inline-flex items-center justify-center">
                <RefreshCw size={26} aria-hidden="true" />
              </span>
              <h1 className="m-0 text-xl font-extrabold text-ink">The panel was updated</h1>
              <p className="m-0 text-sm text-muted leading-relaxed">
                A newer version is available, so this page could not load. Reload to get it. Anything you had not saved on other pages is lost.
              </p>
              <Button variant="primary" icon={RefreshCw} onClick={() => window.location.reload()}>Reload page</Button>
            </div>
          </section>
        </div>
      );
    }
    // The stack when the browser gives one (it starts with the message), else the message alone.
    const details = error?.stack || error?.message || 'Unexpected error';
    return (
      <div className="flex items-center justify-center py-16 md:py-20">
        <section className="bg-card border border-line rounded-2xl shadow-card p-5 md:p-7 min-w-0 max-w-full box-border animate-slideIn">
          <div className="flex flex-col items-center gap-3.5 px-3 py-6 text-center max-w-[440px] mx-auto">
            <span className="w-14 h-14 rounded-2xl bg-red-container text-red inline-flex items-center justify-center">
              <AlertTriangle size={26} aria-hidden="true" />
            </span>
            <h1 className="m-0 text-xl font-extrabold text-ink">Something went wrong displaying this page</h1>
            <p className="m-0 text-sm text-muted leading-relaxed">
              Your data is safe. Try the page again, or go to another page from the menu. If it keeps happening, send the details below to the developer.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-2 min-w-0">
              <Button variant="primary" icon={RefreshCw} onClick={() => this.setState({ error: null })}>Try again</Button>
              {onGoHome && (
                <Button onClick={() => { this.setState({ error: null }); onGoHome(); }}>Go to Overview</Button>
              )}
            </div>
            <details className="w-full text-left">
              <summary className="cursor-pointer text-[13px] font-bold text-jade">Details for the developer</summary>
              <pre className="mt-2 mb-0 px-3 py-2.5 rounded-[10px] bg-page border border-line-soft text-xs text-body whitespace-pre-wrap break-words max-h-48 overflow-auto">{details}</pre>
            </details>
          </div>
        </section>
      </div>
    );
  }
}
