import type { Config } from 'tailwindcss'

export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', '"Inter"', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        primary: '#1A56DB',
        secondary: '#0694A2',
        'bg-app': '#F1F5F9',
        card: '#FFFFFF',
        'text-navy': '#0F172A',
        'text-muted': '#64748B',
        'border-subtle': '#CBD5E1',
        success: '#059669',
        warning: '#D97706',
        urgent: '#DC2626',
      },
    },
  },
  plugins: [],
} satisfies Config
