import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          blue: "#2563eb",
          violet: "#7c3aed",
          cyan: "#06b6d4",
          emerald: "#10b981",
        },
      },
      boxShadow: {
        glass: "0 8px 32px rgba(37, 99, 235, 0.08)",
      },
    },
  },
  plugins: [],
};

export default config;
