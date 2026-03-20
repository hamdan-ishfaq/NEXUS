/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        bg:     '#0d0f12',
        s1:     '#13161b',
        s2:     '#181c22',
        s3:     '#1d222a',
        b1:     '#1e2530',
        b2:     '#27303d',
        b3:     '#30394a',
        cyan:   '#38bdf8',
        teal:   '#2dd4bf',
        amber:  '#f59e0b',
        green:  '#34d399',
        red:    '#f87171',
        purple: '#a78bfa',
        muted:  '#4a6075',
        muted2: '#7a9ab5',
      },
      fontFamily: {
        mono: ['"IBM Plex Mono"', 'monospace'],
        sans: ['Sora', 'sans-serif'],
        serif: ['Fraunces', 'serif'],
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        glow: 'glow 2s ease-in-out infinite alternate',
      },
      keyframes: {
        glow: {
          '0%':   { boxShadow: '0 0 5px #38bdf820' },
          '100%': { boxShadow: '0 0 20px #38bdf850, 0 0 40px #38bdf820' },
        },
      },
    },
  },
  plugins: [],
}
