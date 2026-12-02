/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        mono: ["'JetBrains Mono'", "'Fira Code'", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        // All colors are CSS variables (set in index.css for :root and .dark)
        // so the whole palette swaps for dark mode with zero per-component
        // dark: variants needed anywhere.
        bg: {
          DEFAULT: "rgb(var(--color-bg) / <alpha-value>)",
          panel: "rgb(var(--color-bg-panel) / <alpha-value>)",
          raised: "rgb(var(--color-bg-raised) / <alpha-value>)",
        },
        line: "rgb(var(--color-line) / <alpha-value>)",
        // Secondary: the brand/interactive color (guideline #4E84C4).
        secondary: {
          DEFAULT: "rgb(var(--color-secondary) / <alpha-value>)",
          dim: "rgb(var(--color-secondary-dim) / <alpha-value>)",
          bright: "rgb(var(--color-secondary-bright) / <alpha-value>)",
        },
        // Accent: the four guideline swatches (#54B948/#FBB034/#EF4135/#F15A29),
        // used for backgrounds, dots, icons, borders — contexts with enough
        // size/redundancy that the raw brand hue reads fine.
        accent: {
          green: "rgb(var(--color-accent-green) / <alpha-value>)",
          orange: "rgb(var(--color-accent-orange) / <alpha-value>)",
          red: "rgb(var(--color-accent-red) / <alpha-value>)",
          coral: "rgb(var(--color-accent-coral) / <alpha-value>)",
        },
        // Ink: readable-text-safe derivatives of secondary/accent — same hue
        // family, adjusted for real AA contrast when rendered as small text.
        ink: {
          secondary: "rgb(var(--color-ink-secondary) / <alpha-value>)",
          green: "rgb(var(--color-ink-green) / <alpha-value>)",
          orange: "rgb(var(--color-ink-orange) / <alpha-value>)",
          red: "rgb(var(--color-ink-red) / <alpha-value>)",
          coral: "rgb(var(--color-ink-coral) / <alpha-value>)",
        },
        text: {
          DEFAULT: "rgb(var(--color-text) / <alpha-value>)",
          muted: "rgb(var(--color-text-muted) / <alpha-value>)",
          faint: "rgb(var(--color-text-faint) / <alpha-value>)",
        },
      },
      keyframes: {
        blink: { "0%, 49%": { opacity: 1 }, "50%, 100%": { opacity: 0 } },
        "fade-up": { "0%": { opacity: 0, transform: "translateY(6px)" }, "100%": { opacity: 1, transform: "translateY(0)" } },
        "dot-bounce": { "0%, 80%, 100%": { transform: "translateY(0)", opacity: 0.4 }, "40%": { transform: "translateY(-3px)", opacity: 1 } },
        "soma-pulse": { "0%, 100%": { transform: "scale(1)", opacity: 1 }, "50%": { transform: "scale(1.7)", opacity: 0.4 } },
        pop: { "0%": { transform: "scale(0.4)", opacity: 0 }, "70%": { transform: "scale(1.25)" }, "100%": { transform: "scale(1)", opacity: 1 } },
        shimmer: { "0%": { transform: "translateX(-100%)" }, "100%": { transform: "translateX(400%)" } },
      },
      animation: {
        blink: "blink 1s step-start infinite",
        "fade-up": "fade-up 180ms ease-out both",
        "dot-bounce": "dot-bounce 1.1s ease-in-out infinite",
        "soma-pulse": "soma-pulse 1.6s ease-in-out infinite",
        pop: "pop 260ms ease-out both",
        shimmer: "shimmer 1.6s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
