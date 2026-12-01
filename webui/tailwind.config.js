/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#090d16",
        panel: "#0f1624",
        panelSoft: "#141d2f",
      },
    },
  },
  plugins: [],
};
