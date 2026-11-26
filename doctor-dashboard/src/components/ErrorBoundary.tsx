import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends React.Component<{ children: React.ReactNode }, State> {
  state: State = { hasError: false, message: '' };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error?.message || 'Unexpected application error' };
  }

  componentDidCatch(error: Error) {
    console.error('Doctor dashboard ErrorBoundary caught:', error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-bg-canvas p-6">
          <div className="max-w-md w-full bg-white border border-border-subtle rounded-xl p-6 text-center shadow-sm">
            <AlertTriangle className="w-10 h-10 text-urgent mx-auto mb-3" />
            <h1 className="text-lg font-bold text-text-navy">Something went wrong</h1>
            <p className="text-sm text-text-muted mt-2">{this.state.message}</p>
            <button
              onClick={() => window.location.reload()}
              className="mt-5 inline-flex items-center px-4 py-2 bg-primary text-white rounded-md text-sm font-medium hover:bg-blue-700"
            >
              <RefreshCw className="w-4 h-4 mr-2" /> Reload Dashboard
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
