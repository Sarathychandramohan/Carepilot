import React from 'react';
import { View, Text, TouchableOpacity } from 'react-native';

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
    console.error('Patient app ErrorBoundary caught:', error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <View className="flex-1 items-center justify-center bg-background p-6">
          <Text className="text-textPrimary font-bold text-lg">Something went wrong</Text>
          <Text className="text-textSecondary text-sm text-center mt-2">{this.state.message}</Text>
          <TouchableOpacity
            className="mt-6 bg-primary px-6 py-3 rounded-xl"
            onPress={() => this.setState({ hasError: false, message: '' })}
          >
            <Text className="text-white font-medium">Try Again</Text>
          </TouchableOpacity>
        </View>
      );
    }
    return this.props.children;
  }
}
