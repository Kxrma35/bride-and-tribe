// Rebuild after changing classes in frontend/:
// npx tailwindcss@3.4.17 -i frontend/tailwind.src.css -o frontend/tailwind.css --minify
module.exports = {
  content: ["./frontend/index.html", "./frontend/js/script.js"],
  theme: {
    extend: {
      colors: {
        cream: "#FAF5EE",
        charcoal: "#1E1712",
        gold: "#C09A48",
        goldlight: "#E5D09A",
        terracotta: "#B85638",
        teal: "#2D6A5C",
        champagne: "#EDE0C4",
        ink: "#281E14",
        mist: "#F5EEE5",
        obsidian: "#100D09",
        footer: "#0D1F1B",
      },
      fontFamily: { sans: ["Inter", "system-ui", "sans-serif"] },
    },
  },
};
