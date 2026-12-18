import colors from 'tailwindcss/colors';

/** @type {import('tailwindcss').Config} */

// Every colour is a CSS variable (index.css) holding "r g b", so opacity modifiers work and light/dark switch by
// the data-theme attribute alone. Pages use these names only: no raw hex, no slate-*/violet-* classes.
const token = (name) => `rgb(var(--${name}) / <alpha-value>)`;

export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        page: token('page'),
        card: token('card'),
        ink: token('ink'),
        body: token('body'),
        muted: token('muted'),
        outline: token('outline'),
        line: token('line'),
        'line-soft': token('line-soft'),
        hover: token('hover'),
        track: token('track'),
        jade: token('jade'),
        'jade-container': token('jade-container'),
        'jade-deep': token('jade-deep'),
        'jade-fill': token('jade-fill'),
        'on-jade': token('on-jade'),
        gold: token('gold'),
        'gold-container': token('gold-container'),
        // blue and red keep Tailwind's numbered shades (blue-500, ...) for the pages not yet moved to the tokens.
        blue: { ...colors.blue, DEFAULT: token('blue') },
        'blue-container': token('blue-container'),
        red: { ...colors.red, DEFAULT: token('red') },
        'red-container': token('red-container'),
        'red-deep': token('red-deep'),
        'red-fill': token('red-fill'),
        'red-line': token('red-line'),
        toast: token('toast'),
        'on-toast': token('on-toast'),
        'chart-1': token('chart-1'),
        'chart-2': token('chart-2'),
        'chart-3': token('chart-3'),
      },
      boxShadow: {
        // The soft shadow under cards; --shadow is a dark grey in light mode and black in dark mode (index.css).
        card: '0 1px 2px rgb(var(--shadow) / 0.05)',
      },
      fontFamily: {
        sans: ['Manrope', '"Noto Sans Myanmar"', 'system-ui', 'sans-serif'],
      },
      keyframes: {
        // Still used by the pages that have not moved to the kit yet.
        float: {
          '0%, 100%': { transform: 'translate(0, 0)' },
          '50%': { transform: 'translate(30px, -30px)' },
        },
        'float-reverse': {
          '0%, 100%': { transform: 'translate(0, 0)' },
          '50%': { transform: 'translate(-30px, 30px)' },
        },
        slideUp: {
          'from': { opacity: '0', transform: 'translateY(30px)' },
          'to': { opacity: '1', transform: 'translateY(0)' },
        },
        slideIn: {
          'from': { opacity: '0', transform: 'translateY(20px)' },
          'to': { opacity: '1', transform: 'translateY(0)' },
        },
        fadeIn: {
          'from': { opacity: '0' },
          'to': { opacity: '1' },
        }
      },
      animation: {
        float: 'float 20s ease-in-out infinite',
        'float-reverse': 'float-reverse 15s ease-in-out infinite',
        slideUp: 'slideUp 0.6s ease-out forwards',
        slideIn: 'slideIn 0.5s ease-out forwards',
        fadeIn: 'fadeIn 0.2s ease-out forwards',
      }
    },
  },
  plugins: [],
}
