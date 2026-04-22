/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          50: "#f7f7f8",
          100: "#ececf1",
          200: "#d1d5db",
          600: "#4b5563",
          800: "#1f2937",
          900: "#111827",
        },
      },
    },
  },
  plugins: [],
};
