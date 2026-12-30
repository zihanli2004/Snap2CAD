/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#EEF3FE',
          100: '#DCE7FD',
          200: '#BFD3FA',
          500: '#3567DF',
          600: '#2555CE',
          700: '#1C44AE',
        },
        surface: {
          canvas: '#EEF0F4',
          base: '#F6F7F9',
          muted: '#F1F3F6',
          hover: '#EAECEF',
          border: '#E3E6EC',
          divider: '#ECEFF4',
        },
        ink: {
          900: '#121721',
          700: '#2F3847',
          600: '#4B5565',
          500: '#687385',
          400: '#8892A2',
          300: '#ADB5C2',
        },
      },
      fontFamily: {
        sans: [
          '"PingFang SC"',
          '-apple-system',
          'BlinkMacSystemFont',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          'Inter',
          'sans-serif',
        ],
        mono: [
          '"JetBrains Mono"',
          '"SF Mono"',
          '"Fira Code"',
          'ui-monospace',
          'SFMono-Regular',
          'monospace',
        ],
      },
      boxShadow: {
        card: '0 1px 2px rgba(15, 23, 42, 0.035), 0 0 0 1px rgba(15, 23, 42, 0.02)',
        control: '0 1px 2px rgba(15, 23, 42, 0.05), inset 0 -1px 0 rgba(15, 23, 42, 0.03)',
        float: '0 4px 16px rgba(15, 23, 42, 0.08)',
        soft: '0 10px 30px rgba(15, 23, 42, 0.09)',
        shell: '0 20px 60px rgba(15, 23, 42, 0.10), 0 1px 3px rgba(15, 23, 42, 0.04)',
      },
    },
  },
  plugins: [],
}
