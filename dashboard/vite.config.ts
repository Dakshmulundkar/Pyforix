import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";
export default defineConfig({
  // Monaco also ships a vendored copy. Route its imports to the patched package.
  resolve: {
    alias: [
      { find: /^\.\/dompurify\/dompurify\.js$/, replacement: "dompurify" },
    ],
  },
  plugins: [tailwindcss()],
  build: {
    target: "es2022",
    outDir: "../src/pyforix/api/static",
    emptyOutDir: true,
    license: { fileName: "THIRD_PARTY_LICENSES.md" },
  },
  test: { include: ["src/**/*.test.ts"] },
});
