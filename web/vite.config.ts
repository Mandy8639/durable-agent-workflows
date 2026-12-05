import { defineConfig } from "vite";

// Static demo for GitHub Pages: relative asset paths (base "./") so the
// site works from a project subpath, and the eval snapshot is bundled at
// build time (src/data.json) so the page needs no server and no fetch.
export default defineConfig({
  base: "./",
  build: {
    outDir: "../docs",
    emptyOutDir: true,
  },
});
