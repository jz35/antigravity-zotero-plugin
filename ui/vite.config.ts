import path from "node:path";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

export default defineConfig({
  publicDir: false,
  plugins: [viteSingleFile()],
  esbuild: {
    jsxFactory: "h",
    jsxFragment: "Fragment",
    jsxImportSource: "preact",
  },
  build: {
    target: "es2022",
    outDir: path.resolve(__dirname, "../server/zotero_server/assets"),
    emptyOutDir: false,
    assetsInlineLimit: 100_000_000,
    cssCodeSplit: false,
    rollupOptions: {
      input: path.resolve(__dirname, "reader.html"),
      output: {
        inlineDynamicImports: true,
      },
    },
  },
});
