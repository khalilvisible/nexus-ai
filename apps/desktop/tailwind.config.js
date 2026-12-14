import typography from "@tailwindcss/typography";

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        nexus: {
          950: "#070908",
          900: "#0b0e0d",
          850: "#101412",
          800: "#151a17",
          700: "#202823",
          600: "#2c3730",
          500: "#46564d",
          400: "#71847a",
          300: "#9aaea3",
          200: "#c6d4cc",
          100: "#e8efeb",
          50: "#f5f8f6",
        },
        accent: {
          300: "#6ee7b7",
          400: "#34d399",
          500: "#10b981",
          600: "#059669",
        },
      },
      fontFamily: {
        sans: ["Inter", "Segoe UI", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "Cascadia Code", "SFMono-Regular", "Consolas", "monospace"],
      },
      boxShadow: {
        panel: "0 1px 0 rgba(255,255,255,0.03) inset, 0 16px 40px rgba(0,0,0,0.22)",
        glow: "0 0 0 1px rgba(16,185,129,0.22), 0 0 32px rgba(16,185,129,0.08)",
      },
      animation: {
        "fade-in": "fadeIn 160ms ease-out",
        "slide-up": "slideUp 180ms ease-out",
        "pulse-soft": "pulseSoft 2.4s ease-in-out infinite",
      },
      keyframes: {
        fadeIn: {
          from: { opacity: "0" },
          to: { opacity: "1" },
        },
        slideUp: {
          from: { opacity: "0", transform: "translateY(6px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
        pulseSoft: {
          "0%, 100%": { opacity: "0.45" },
          "50%": { opacity: "1" },
        },
      },
    },
  },
  plugins: [typography],
};
