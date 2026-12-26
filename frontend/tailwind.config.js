/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        coal: "#140807",
        coallight: "#1F0E0B",
        ember: "#FF4D3D",
        emberdark: "#B71C12",
        gold: "#E8B84A",
        golddeep: "#9A6B1F",
        cream: "#FFF6EA",
      },
      borderRadius: { xl: "12px" },
      boxShadow: { card: "0 8px 30px rgba(0,0,0,.45)" },
    },
  },
  plugins: [],
};
